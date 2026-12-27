// nfsplus_dds.dll: the texture converter of the mod editor (dll/dds_pack.h) for the Blender toolkit
// (nfsplus_toolkit/dds.py). A BC7 DDS file with all mips. Python loads it with ctypes.
#include "dds_pack.h"

#include <cstdio>
#include <cstring>
#include <fstream>

#define NFSPLUS_API extern "C" __declspec(dllexport)

namespace
{
	int fail(const std::string &text, char *error, int size)
	{
		if (error && size > 0)
			std::snprintf(error, size_t(size), "%s", text.c_str());
		return 0;
	}
}

// Writes the DDS file of an image. rgba: the rows from the top, 4 bytes for each pixel. 1: written, 0: `error` tells why.
NFSPLUS_API int nfsplus_dds_write(const uint8_t *rgba, int width, int height, int srgb, const wchar_t *out, char *error, int size)
{
	try
	{
		DdsImage image;
		image.width = width;
		image.height = height;
		image.rgba.assign(rgba, rgba + size_t(width) * size_t(height) * 4);
		std::vector<uint8_t> bytes;
		std::string text;
		if (!dds_encode(image, {srgb != 0, true}, bytes, text))
			return fail(text, error, size);
		std::ofstream file(std::filesystem::path(out), std::ios::binary | std::ios::trunc);
		if (!file || !file.write(reinterpret_cast<const char *>(bytes.data()), std::streamsize(bytes.size())))
			return fail("cannot write the file", error, size);
		return 1;
	}
	catch (const std::exception &e)
	{
		return fail(e.what(), error, size);
	}
}

// Converts an image file (PNG, TGA, JPEG, WebP, BMP, TIFF) to a DDS file, as Convert of the mod editor does.
// color: 1 a color texture (sRGB), 0 data, -1 the end of the file name tells it (dds_is_data_map).
// Returns 1 for data, 2 for color, 0: `error` tells why.
NFSPLUS_API int nfsplus_dds_convert(const wchar_t *image, const wchar_t *out, int color, char *error, int size)
{
	try
	{
		const bool srgb = color < 0 ? !dds_is_data_map(image) : color != 0;
		std::vector<std::string> log;
		std::string text;
		if (!dds_pack(image, out, {srgb, true}, log, text))
			return fail(text, error, size);
		return srgb ? 2 : 1;
	}
	catch (const std::exception &e)
	{
		return fail(e.what(), error, size);
	}
}
