#pragma once

// The texture converter of the mod editor: an image to the DDS file of the addon: a DX10 header and all mips down to 1 x 1, R8G8B8A8 or BC7, UNORM or UNORM_SRGB.
//
// The BC7 encoder is bc7enc (MIT, modes 1, 5, 6 and 7). The mips of a color texture are averages in linear light. Each
// pixel counts with its alpha.

#include <cstdint>
#include <filesystem>
#include <string>
#include <vector>

struct DdsImage
{
	int width = 0, height = 0;
	std::vector<uint8_t> rgba; // the rows from the top, 4 bytes for each pixel
};

// Reads an image: PNG, JPEG, WebP, BMP, TIFF, GIF (Windows Imaging Component), TGA (stb_image). False: `error` tells why.
bool image_load(const std::filesystem::path &path, DdsImage &out, std::string &error);

// The image at another size: a box filter by area (a color image in linear light, each pixel with its alpha; a data image
// each channel as it is). Larger: the nearest pixel.
DdsImage image_resize(const DdsImage &image, int width, int height, bool srgb);

struct DdsOptions
{
	bool srgb = false; // a color texture (UNORM_SRGB): mips in linear light, perceptual BC7 weights
	bool bc7 = false;  // BC7, else R8G8B8A8
};

// The DDS file of an image (all mips), in memory.
bool dds_encode(const DdsImage &image, const DdsOptions &options, std::vector<uint8_t> &out, std::string &error);

// Reads an image and writes its DDS file (a new file, then a rename). `log` gets one line.
bool dds_pack(const std::filesystem::path &image, const std::filesystem::path &out, const DdsOptions &options,
			  std::vector<std::string> &log, std::string &error);

// A data map (not a color texture) by the end of its file name without the extension: _m, _n, _na, _nd, _no, _r, _ao,
// _mask, normal, rough, roughness, metal, metallic, mask.
bool dds_is_data_map(const std::filesystem::path &image);

// A file that image_load reads, by its extension.
bool dds_is_image(const std::filesystem::path &path);

// The first mip of a DDS file of the addon (BC7 or R8G8B8A8), decoded (the test). False: not such a file.
bool dds_decode_first(const std::filesystem::path &dds, DdsImage &out, std::string &error);
