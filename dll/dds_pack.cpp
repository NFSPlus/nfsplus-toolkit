#include "dds_pack.h"

#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <wincodec.h>

#include <bc7decomp.h>
#include <bc7enc.h>

#define STB_IMAGE_STATIC
#define STB_IMAGE_IMPLEMENTATION
#define STBI_ONLY_TGA
#define STBI_ONLY_PNG
#define STBI_ONLY_JPEG
#define STBI_ONLY_BMP
#include <stb_image.h>

#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <mutex>
#include <thread>

namespace
{
	constexpr uint32_t kR8G8B8A8Unorm = 28, kR8G8B8A8Srgb = 29, kBc7Unorm = 98, kBc7Srgb = 99;

	std::string narrow(const std::filesystem::path &p)
	{
		return p.u8string();
	}

	bool read_bytes(const std::filesystem::path &path, std::vector<uint8_t> &out)
	{
		std::ifstream file(path, std::ios::binary);
		if (!file)
			return false;
		out.assign(std::istreambuf_iterator<char>(file), std::istreambuf_iterator<char>());
		return true;
	}

	std::string lower(std::string s)
	{
		for (char &c : s)
			if (c >= 'A' && c <= 'Z')
				c = char(c - 'A' + 'a');
		return s;
	}

	bool ends_with(const std::string &s, const char *end)
	{
		const size_t n = std::strlen(end);
		return s.size() >= n && s.compare(s.size() - n, n, end) == 0;
	}

	// ---- the read of an image ------------------------------------------------------------------------------------------

	template <class T>
	struct Com
	{
		T *p = nullptr;
		~Com()
		{
			if (p)
				p->Release();
		}
		T **put() { return &p; }
		T *operator->() const { return p; }
	};

	bool load_wic(const std::filesystem::path &path, DdsImage &out, std::string &error)
	{
		// COM on this thread (the editor: a thread of its own; the tool: the main thread). Another model of the thread is
		// also good.
		const HRESULT init = CoInitializeEx(nullptr, COINIT_MULTITHREADED);
		const bool uninit = SUCCEEDED(init);
		bool ok = false;
		{
			Com<IWICImagingFactory> factory;
			Com<IWICBitmapDecoder> decoder;
			Com<IWICBitmapFrameDecode> frame;
			Com<IWICFormatConverter> converter;
			UINT w = 0, h = 0;
			HRESULT hr = CoCreateInstance(CLSID_WICImagingFactory, nullptr, CLSCTX_INPROC_SERVER, IID_PPV_ARGS(factory.put()));
			if (SUCCEEDED(hr))
				hr = factory->CreateDecoderFromFilename(path.c_str(), nullptr, GENERIC_READ, WICDecodeMetadataCacheOnDemand,
														decoder.put());
			if (SUCCEEDED(hr))
				hr = decoder->GetFrame(0, frame.put());
			if (SUCCEEDED(hr))
				hr = factory->CreateFormatConverter(converter.put());
			// Straight (not premultiplied) RGBA, 8 bits each, no color management (as Pillow).
			if (SUCCEEDED(hr))
				hr = converter->Initialize(frame.p, GUID_WICPixelFormat32bppRGBA, WICBitmapDitherTypeNone, nullptr, 0.0,
										   WICBitmapPaletteTypeCustom);
			if (SUCCEEDED(hr))
				hr = converter->GetSize(&w, &h);
			if (SUCCEEDED(hr) && (w == 0 || h == 0 || w > 32768 || h > 32768))
				hr = E_FAIL;
			if (SUCCEEDED(hr))
			{
				out.width = int(w);
				out.height = int(h);
				out.rgba.resize(size_t(w) * h * 4);
				hr = converter->CopyPixels(nullptr, w * 4, UINT(out.rgba.size()), out.rgba.data());
			}
			ok = SUCCEEDED(hr);
			if (!ok)
			{
				char text[64];
				std::snprintf(text, sizeof(text), "the Windows Imaging Component cannot read it (0x%08lX)", static_cast<unsigned long>(hr));
				error = text;
			}
		}
		if (uninit)
			CoUninitialize();
		return ok;
	}

	bool load_stb(const std::filesystem::path &path, DdsImage &out, std::string &error)
	{
		std::vector<uint8_t> bytes;
		if (!read_bytes(path, bytes))
		{
			error = "cannot open the file";
			return false;
		}
		int w = 0, h = 0, n = 0;
		stbi_uc *pixels = stbi_load_from_memory(bytes.data(), int(bytes.size()), &w, &h, &n, 4);
		if (!pixels)
		{
			error = std::string("stb_image: ") + stbi_failure_reason();
			return false;
		}
		out.width = w;
		out.height = h;
		out.rgba.assign(pixels, pixels + size_t(w) * size_t(h) * 4);
		stbi_image_free(pixels);
		return true;
	}

	// ---- the mips ----------------------------------------------------------------------------------------------------

	float to_linear(float c)
	{
		return c <= 0.04045f ? c / 12.92f : std::pow((c + 0.055f) / 1.055f, 2.4f);
	}

	float to_srgb(float c)
	{
		c = std::clamp(c, 0.0f, 1.0f);
		return c <= 0.0031308f ? c * 12.92f : 1.055f * std::pow(c, 1.0f / 2.4f) - 0.055f;
	}

	// A mip in floats: for each pixel the color with its alpha (r a, g a, b a), the alpha, and the color without the
	// alpha (for an area with no alpha at all: its color stays). A color texture has linear values.
	constexpr int kChannels = 7;
	struct Level
	{
		int width = 0, height = 0;
		std::vector<float> px;
	};

	Level level_of(const DdsImage &image, bool srgb)
	{
		float table[256];
		for (int i = 0; i < 256; ++i)
			table[i] = srgb ? to_linear(float(i) / 255.0f) : float(i) / 255.0f;
		Level l;
		l.width = image.width;
		l.height = image.height;
		l.px.resize(size_t(l.width) * l.height * kChannels);
		for (size_t i = 0; i < size_t(l.width) * l.height; ++i)
		{
			const uint8_t *s = &image.rgba[i * 4];
			float *d = &l.px[i * kChannels];
			const float a = float(s[3]) / 255.0f;
			// A color texture: each pixel counts with its alpha. A data map: the alpha is a channel of data, not a cover.
			const float weight = srgb ? a : 1.0f;
			for (int c = 0; c < 3; ++c)
			{
				d[c] = table[s[c]] * weight;
				d[4 + c] = table[s[c]];
			}
			d[3] = a;
		}
		return l;
	}

	// The weights of a box filter from n to m pixels on one axis: each new pixel is the average of its area.
	struct Tap
	{
		int from;
		std::vector<float> weights;
	};

	std::vector<Tap> taps(int n, int m)
	{
		std::vector<Tap> out(static_cast<size_t>(m));
		const double scale = double(n) / m;
		for (int i = 0; i < m; ++i)
		{
			const double lo = i * scale, hi = (i + 1) * scale;
			Tap &t = out[size_t(i)];
			t.from = int(std::floor(lo));
			for (int j = std::max(0, t.from); j < n && j < hi; ++j)
				t.weights.push_back(float((std::min(hi, double(j + 1)) - std::max(lo, double(j))) / scale));
		}
		return out;
	}

	// A box filter by area to the size w x h (smaller: the average of the area of each pixel; larger: the nearest pixel).
	Level resample(const Level &src, int w, int h)
	{
		Level d;
		d.width = w;
		d.height = h;
		const std::vector<Tap> tx = taps(src.width, d.width), ty = taps(src.height, d.height);
		// The columns first (width), then the rows.
		std::vector<float> mid(size_t(d.width) * src.height * kChannels, 0.0f);
		for (int y = 0; y < src.height; ++y)
			for (int x = 0; x < d.width; ++x)
			{
				float *o = &mid[(size_t(y) * d.width + x) * kChannels];
				const Tap &t = tx[size_t(x)];
				for (size_t k = 0; k < t.weights.size(); ++k)
				{
					const float *s = &src.px[(size_t(y) * src.width + size_t(t.from) + k) * kChannels];
					for (int c = 0; c < kChannels; ++c)
						o[c] += s[c] * t.weights[k];
				}
			}
		d.px.assign(size_t(d.width) * d.height * kChannels, 0.0f);
		for (int y = 0; y < d.height; ++y)
		{
			const Tap &t = ty[size_t(y)];
			for (int x = 0; x < d.width; ++x)
			{
				float *o = &d.px[(size_t(y) * d.width + x) * kChannels];
				for (size_t k = 0; k < t.weights.size(); ++k)
				{
					const float *s = &mid[((size_t(t.from) + k) * d.width + x) * kChannels];
					for (int c = 0; c < kChannels; ++c)
						o[c] += s[c] * t.weights[k];
				}
			}
		}
		return d;
	}

	Level half(const Level &src)
	{
		return resample(src, std::max(1, src.width / 2), std::max(1, src.height / 2));
	}

	DdsImage image_of(const Level &l, bool srgb)
	{
		DdsImage out;
		out.width = l.width;
		out.height = l.height;
		out.rgba.resize(size_t(l.width) * l.height * 4);
		for (size_t i = 0; i < size_t(l.width) * l.height; ++i)
		{
			const float *s = &l.px[i * kChannels];
			uint8_t *d = &out.rgba[i * 4];
			const float a = s[3];
			for (int c = 0; c < 3; ++c)
			{
				const float v = !srgb ? s[c] : a > 1e-6f ? s[c] / a : s[4 + c];
				d[c] = uint8_t(std::lround(std::clamp(srgb ? to_srgb(v) : v, 0.0f, 1.0f) * 255.0f));
			}
			d[3] = uint8_t(std::lround(std::clamp(a, 0.0f, 1.0f) * 255.0f));
		}
		return out;
	}

	// ---- BC7 -----------------------------------------------------------------------------------------------------------

	std::once_flag s_bc7_init;

	void encode_bc7(const DdsImage &image, bool srgb, std::vector<uint8_t> &out)
	{
		std::call_once(s_bc7_init, [] { bc7enc_compress_block_init(); });
		bc7enc_compress_block_params params;
		bc7enc_compress_block_params_init(&params);
		if (!srgb)
			bc7enc_compress_block_params_init_linear_weights(&params); // a data map: each channel the same
		const int bw = (image.width + 3) / 4, bh = (image.height + 3) / 4;
		const size_t start = out.size();
		out.resize(start + size_t(bw) * bh * 16);
		uint8_t *blocks = out.data() + start;
		std::atomic<int> next{0};
		auto work = [&]
		{
			uint8_t px[64];
			for (int by; (by = next.fetch_add(1)) < bh;)
				for (int bx = 0; bx < bw; ++bx)
				{
					// The edge pixels repeat up to a multiple of 4.
					for (int y = 0; y < 4; ++y)
						for (int x = 0; x < 4; ++x)
						{
							const int sx = std::min(bx * 4 + x, image.width - 1), sy = std::min(by * 4 + y, image.height - 1);
							std::memcpy(px + (y * 4 + x) * 4, &image.rgba[(size_t(sy) * image.width + sx) * 4], 4);
						}
					bc7enc_compress_block(blocks + (size_t(by) * bw + bx) * 16, px, &params);
				}
		};
		const unsigned n = std::clamp(std::thread::hardware_concurrency(), 1u, 32u);
		std::vector<std::thread> threads;
		for (unsigned i = 1; i < n && int(i) < bh; ++i)
			threads.emplace_back(work);
		work();
		for (std::thread &t : threads)
			t.join();
	}

	void put32(std::vector<uint8_t> &out, uint32_t v)
	{
		for (int i = 0; i < 4; ++i)
			out.push_back(uint8_t(v >> (8 * i)));
	}

	uint32_t get32(const std::vector<uint8_t> &b, size_t at)
	{
		return uint32_t(b[at]) | uint32_t(b[at + 1]) << 8 | uint32_t(b[at + 2]) << 16 | uint32_t(b[at + 3]) << 24;
	}
}

bool image_load(const std::filesystem::path &path, DdsImage &out, std::string &error)
{
	out = DdsImage{};
	const std::string ext = lower(narrow(path.extension()));
	if (ext == ".tga")
		return load_stb(path, out, error);
	if (load_wic(path, out, error))
		return true;
	// No codec of Windows for this file: stb_image (PNG, JPEG, BMP) as a second way.
	std::string second;
	if (load_stb(path, out, second))
		return true;
	error += ", " + second;
	return false;
}

DdsImage image_resize(const DdsImage &image, int width, int height, bool srgb)
{
	if (image.width == width && image.height == height)
		return image;
	return image_of(resample(level_of(image, srgb), std::max(1, width), std::max(1, height)), srgb);
}

bool dds_encode(const DdsImage &image, const DdsOptions &options, std::vector<uint8_t> &out, std::string &error)
{
	if (image.width <= 0 || image.height <= 0 || image.rgba.size() != size_t(image.width) * image.height * 4)
	{
		error = "no pixels";
		return false;
	}
	// The mips: the first is the image itself, each next one half of the one before (at least 1 x 1).
	std::vector<DdsImage> mips{image};
	Level level;
	while (mips.back().width > 1 || mips.back().height > 1)
	{
		level = mips.size() == 1 ? half(level_of(image, options.srgb)) : half(level);
		mips.push_back(image_of(level, options.srgb));
	}
	std::vector<uint8_t> data;
	std::vector<size_t> sizes;
	for (const DdsImage &m : mips)
	{
		const size_t before = data.size();
		if (options.bc7)
			encode_bc7(m, options.srgb, data);
		else
			data.insert(data.end(), m.rgba.begin(), m.rgba.end());
		sizes.push_back(data.size() - before);
	}
	const uint32_t format = options.bc7 ? (options.srgb ? kBc7Srgb : kBc7Unorm) : (options.srgb ? kR8G8B8A8Srgb : kR8G8B8A8Unorm);
	// DDS_HEADER: size, flags (caps, height, width, pitch or linear size, pixel format,
	// mip count), height, width, pitch or linear size, depth, mip count, 11 reserved, the pixel format (size, DDPF_FOURCC,
	// "DX10"), caps (texture, mipmap, complex).
	const uint32_t flags = options.bc7 ? (0x1 | 0x2 | 0x4 | 0x1000 | 0x20000 | 0x80000) : (0x1 | 0x2 | 0x4 | 0x8 | 0x1000 | 0x20000);
	const uint32_t pitch = options.bc7 ? uint32_t(sizes[0]) : uint32_t(image.width) * 4;
	out.clear();
	out.insert(out.end(), {'D', 'D', 'S', ' '});
	for (uint32_t v : {124u, flags, uint32_t(image.height), uint32_t(image.width), pitch, 0u, uint32_t(mips.size())})
		put32(out, v);
	out.resize(out.size() + 44, 0);
	put32(out, 32);
	put32(out, 0x4);
	out.insert(out.end(), {'D', 'X', '1', '0'});
	out.resize(out.size() + 20, 0);
	for (uint32_t v : {0x1000u | 0x400000u | 0x8u, 0u, 0u, 0u, 0u})
		put32(out, v);
	// DDS_HEADER_DXT10: the format, 2D, no flags, array size 1, alpha mode unknown.
	for (uint32_t v : {format, 3u, 0u, 1u, 0u})
		put32(out, v);
	if (out.size() != 148)
	{
		error = "the header is not 148 bytes";
		return false;
	}
	out.insert(out.end(), data.begin(), data.end());
	return true;
}

bool dds_pack(const std::filesystem::path &image, const std::filesystem::path &out, const DdsOptions &options,
			  std::vector<std::string> &log, std::string &error)
{
	DdsImage pixels;
	if (!image_load(image, pixels, error))
	{
		error = narrow(image.filename()) + ": " + error;
		return false;
	}
	std::vector<uint8_t> bytes;
	if (!dds_encode(pixels, options, bytes, error))
		return false;
	std::filesystem::path temp = out;
	temp += ".tmp";
	{
		std::ofstream file(temp, std::ios::binary | std::ios::trunc);
		if (!file || !file.write(reinterpret_cast<const char *>(bytes.data()), std::streamsize(bytes.size())))
		{
			error = "cannot write " + narrow(temp);
			return false;
		}
	}
	if (!MoveFileExW(temp.c_str(), out.c_str(), MOVEFILE_REPLACE_EXISTING))
	{
		std::error_code ec;
		std::filesystem::remove(temp, ec);
		error = "cannot write " + narrow(out);
		return false;
	}
	int mips = 1;
	for (int w = pixels.width, h = pixels.height; w > 1 || h > 1; w = std::max(1, w / 2), h = std::max(1, h / 2))
		++mips;
	char line[1024];
	std::snprintf(line, sizeof(line), "%s: %d x %d, %d mips, %s%s -> %s", narrow(image).c_str(), pixels.width, pixels.height, mips,
				  options.bc7 ? "BC7 " : "", options.srgb ? "SRGB" : "UNORM", narrow(out).c_str());
	log.push_back(line);
	return true;
}

bool dds_is_data_map(const std::filesystem::path &image)
{
	const std::string stem = lower(narrow(image.stem()));
	for (const char *end : {"_m", "_n", "_na", "_nd", "_no", "_r", "_ao", "_ea", "_mask", "normal", "rough", "roughness", "metal", "metallic",
							"mask"})
		if (ends_with(stem, end))
			return true;
	return false;
}

bool dds_is_image(const std::filesystem::path &path)
{
	const std::string ext = lower(narrow(path.extension()));
	for (const char *e : {".png", ".webp", ".jpg", ".jpeg", ".tga", ".bmp", ".tif", ".tiff"})
		if (ext == e)
			return true;
	return false;
}

bool dds_decode_first(const std::filesystem::path &dds, DdsImage &out, std::string &error)
{
	std::vector<uint8_t> b;
	if (!read_bytes(dds, b) || b.size() < 148 || std::memcmp(b.data(), "DDS ", 4) != 0 || std::memcmp(b.data() + 84, "DX10", 4) != 0)
	{
		error = "not a DDS file with a DX10 header";
		return false;
	}
	out.height = int(get32(b, 12));
	out.width = int(get32(b, 16));
	const uint32_t format = get32(b, 128);
	out.rgba.resize(size_t(out.width) * out.height * 4);
	if (format == kR8G8B8A8Unorm || format == kR8G8B8A8Srgb)
	{
		if (b.size() < 148 + out.rgba.size())
		{
			error = "the file is short";
			return false;
		}
		std::memcpy(out.rgba.data(), b.data() + 148, out.rgba.size());
		return true;
	}
	if (format != kBc7Unorm && format != kBc7Srgb)
	{
		error = "not BC7 or R8G8B8A8";
		return false;
	}
	const int bw = (out.width + 3) / 4, bh = (out.height + 3) / 4;
	if (b.size() < 148 + size_t(bw) * bh * 16)
	{
		error = "the file is short";
		return false;
	}
	for (int by = 0; by < bh; ++by)
		for (int bx = 0; bx < bw; ++bx)
		{
			bc7decomp::color_rgba px[16];
			bc7decomp::unpack_bc7(b.data() + 148 + (size_t(by) * bw + bx) * 16, px);
			for (int y = 0; y < 4; ++y)
				for (int x = 0; x < 4; ++x)
				{
					const int sx = bx * 4 + x, sy = by * 4 + y;
					if (sx < out.width && sy < out.height)
						std::memcpy(&out.rgba[(size_t(sy) * out.width + sx) * 4], &px[y * 4 + x], 4);
				}
		}
	return true;
}
