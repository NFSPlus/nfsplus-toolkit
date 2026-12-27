#pragma once

// The livery layout of a car body: the regions of the wrap
// editor on the UV 2 of the body, and the overlaps in UV 2. The mesh packer makes MaskUv with it. The Blender toolkit
// publishes this file: no game code and no game addresses.

#include <array>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>

enum LiveryRegion : uint8_t
{
	kLiveryNone,  // a cell of no region: the bake draws no decal on the triangle
	kLiveryTop,
	kLiverySideL,
	kLiverySideR,
	kLiveryBumperF,
	kLiveryBumperR,
	kLiveryWindowFr,
	kLiveryWindowL,
	kLiveryWindowR,
	kLiveryWindowRr,
	kLiverySpoiler,
	kLiveryRegions
};

extern const char *const kLiveryRegionNames[kLiveryRegions];

// The whole-number part of MaskUv (u, v) of each region: the cell of the 16 x 16 grid of the game - 8.
extern const int kLiveryCell[kLiveryRegions][2];

// The kind of a section for the bake (the default MaterialNameFilter of the game): 1 paint, 2 window
// glass, 0 no livery.
int livery_kind(const std::string &section);

// A livery section of a mesh (one LOD).
struct LiverySection
{
	std::string name;
	std::vector<std::array<double, 3>> pos;     // the frame of the car: x left, y up, z forward (m)
	std::vector<std::array<double, 3>> normal;  // empty: the normals of the faces
	std::vector<std::array<double, 2>> uv;      // UV 2 in the space of the texture (v down: 1 - v of Blender)
	std::vector<std::array<double, 2>> mask;    // the game value of MaskUv (empty: not made yet)
	std::vector<uint32_t> indices;
};

// The region of each triangle of each section, from the UV 2 islands. On the stock cars, each UV 2 island has one region
// (2026-12-17: the 310 islands of three cars). The shape of the island picks the region: the view (top, side, front or
// rear) that looks most like the island. A small island, or an island with no clear view, also counts the distance in
// UV 2 to the large islands of each region. An island with less than a tenth of the usual texels for its size has no
// region (the stock cars make the hidden painted faces small). A pane of window glass has the region of its normal.
// sections: one LOD. warnings: the pieces with their UV 2 on the wrong side of the layout.
std::vector<std::vector<LiveryRegion>> livery_regions(const std::vector<LiverySection> &sections, std::vector<std::string> &warnings);

// The place of each corner in the decal space of its region (the fraction of MaskUv), 3 for each triangle. On the stock
// cars, the place is a turned copy of UV 2 inside each island, with one scale for the car (2026-12-28: 13 cars, about
// 2 mm). Thus a decal has the shape of the unwrap, and it does not stretch on the side of a bumper. The flat view of the
// region gives the place and the turn of the island. An island that stretches more than the flat view uses the flat view.
// per_meter: the decal space for a meter on the car.
struct LiveryPlaces
{
	std::vector<std::vector<std::array<double, 2>>> corners;
	double per_meter = 0;
	size_t unwrapped = 0, flat = 0;  // the islands of each kind
};
LiveryPlaces livery_places(const std::vector<LiverySection> &sections, const std::vector<std::vector<LiveryRegion>> &regions);

// The region of a triangle as the game reads it from MaskUv. drawn false: the game skips the triangle (two
// corners with the same value), or its cell belongs to no region. known false: a cell that no region and no stock car
// uses.
LiveryRegion livery_region_of(const LiverySection &s, size_t triangle, bool &drawn, bool *known = nullptr);

// Two sections that the bake draws at the same texels of UV 2, with another place in the decal space: a decal on one
// also shows on the other. a and b can be the same section.
struct LiveryOverlap
{
	size_t a = 0, b = 0;            // the index of each section
	size_t texels = 0;              // of a texture of 2048 x 2048
	double lo[2] = {}, hi[2] = {};  // the place in UV 2
	LiveryRegion region_a = kLiveryNone, region_b = kLiveryNone;
	double offset = 0;              // the same region: the mean distance in the decal space
	// The island runs the other way than the most UV 2 of its region: its picture is mirrored in the shared texels.
	bool mirrored_a = false, mirrored_b = false;
};

// together: the two sections can be on the car at the same time (the options of the mod). Empty: each pair can. The
// largest overlap is first. Each pair of regions is an overlap of its own. map: not null: for each texel of a texture of 2048 x 2048, 1 for an overlap.
std::vector<LiveryOverlap> livery_overlaps(const std::vector<LiverySection> &sections,
	const std::function<bool(const std::string &, const std::string &)> &together = {}, std::vector<uint8_t> *map = nullptr);

// An overlap as a line for the log, with its place in the UV editor of Blender. per_meter: the decal space for a meter on
// the car (0: not known, the line has no distance).
std::string livery_overlap_text(const std::vector<LiverySection> &sections, const LiveryOverlap &o, double per_meter = 0);
