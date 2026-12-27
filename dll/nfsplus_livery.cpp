// The livery check of the Blender toolkit (nfsplus_toolkit/livery.py), a part of nfsplus_dds.dll. The rules are
// those of the mesh packer (dll/livery_layout.h), thus Blender shows the regions and the overlaps that the packer finds.
#include "livery_layout.h"

#include <algorithm>
#include <array>
#include <cmath>
#include <map>
#include <string>
#include <vector>

struct NfsplusOverlap
{
	int a, b, texels, region_a, region_b, mirrored_a, mirrored_b;
	float lo[2], hi[2];  // the place in UV 2 of Blender
	float meters;        // the same region: the mean distance on the car
};

// count: the sections (an object of Blender each). kinds: 1 paint, 2 window glass. vertices, triangles: the numbers of each section.
// pos, normal: x left, y up, z forward (m). uv: UV 2 of Blender. indices: 3 for each triangle, from 0 in each section.
// together: count x count bytes, 0: the options never show the two sections together.
// regions: the LiveryRegion of each triangle. places: 2 for each corner: the place in the decal space of its region (m on the car).
// map: 2048 x 2048 bytes, 1 for an overlap, the first row is v 1. wrong: 1 for a section with a piece on the side of the other side.
// Returns the number of the overlaps (at most `limit` go into `overlaps`), or -1.
extern "C" __declspec(dllexport) int nfsplus_livery(int count, const int *kinds, const int *vertices, const int *triangles,
	const double *pos, const double *normal, const double *uv, const uint32_t *indices, const uint8_t *together, uint8_t *regions,
	float *places, uint8_t *map, uint8_t *wrong, NfsplusOverlap *overlaps, int limit)
{
	try
	{
		std::vector<LiverySection> sections(static_cast<size_t>(count));
		for (size_t s = 0, at = 0, tri = 0; s < sections.size(); ++s)
		{
			LiverySection &x = sections[s];
			x.name = (kinds[s] == 2 ? "m_glass_window_" : "m_carpaint_") + std::to_string(s) + "#";
			for (int v = 0; v < vertices[s]; ++v, ++at)
			{
				x.pos.push_back({pos[3 * at], pos[3 * at + 1], pos[3 * at + 2]});
				x.normal.push_back({normal[3 * at], normal[3 * at + 1], normal[3 * at + 2]});
				x.uv.push_back({uv[2 * at], 1 - uv[2 * at + 1]});
			}
			x.indices.assign(indices + 3 * tri, indices + 3 * (tri + size_t(triangles[s])));
			tri += size_t(triangles[s]);
		}
		std::vector<std::string> warnings;
		const std::vector<std::vector<LiveryRegion>> found = livery_regions(sections, warnings);
		for (size_t s = 0; s < sections.size(); ++s)
		{
			const std::string name = " " + sections[s].name + ":";
			wrong[s] = std::any_of(warnings.begin(), warnings.end(), [&](const std::string &w) { return w.find(name) != std::string::npos; });
		}
		// The place in the decal space, as the mesh packer makes it. A vertex of two regions becomes two vertices.
		const LiveryPlaces all = livery_places(sections, found);
		const double k = all.per_meter;
		auto stored = [](double g) { return int64_t(g / 5 * 32767) / 32767.0 * 5; };
		for (size_t s = 0, corner = 0, triangle = 0; s < sections.size(); ++s)
		{
			LiverySection &x = sections[s], out;
			out.name = x.name;
			std::map<std::pair<uint32_t, int>, uint32_t> index_of;
			for (size_t t = 0; t < found[s].size(); ++t)
			{
				const LiveryRegion r = found[s][t];
				regions[triangle++] = uint8_t(r);
				for (size_t c = 0; c < 3; ++c)
				{
					const uint32_t old = x.indices[3 * t + c];
					const auto [it, fresh] = index_of.try_emplace({old, int(r)}, uint32_t(out.pos.size()));
					const std::array<double, 2> &f = all.corners[s][3 * t + c];
					if (fresh)
					{
						out.pos.push_back(x.pos[old]);
						out.normal.push_back(x.normal[old]);
						out.uv.push_back(x.uv[old]);
						out.mask.push_back({stored(kLiveryCell[r][0] + std::clamp(f[0], 0.001, 0.999)), stored(kLiveryCell[r][1] + std::clamp(f[1], 0.001, 0.999))});
					}
					out.indices.push_back(it->second);
					places[corner++] = float(f[0] / k);
					places[corner++] = float(f[1] / k);
				}
			}
			x = std::move(out);
		}
		std::vector<uint8_t> shared;
		auto possible = [&](const std::string &a, const std::string &b) {
			auto number = [](const std::string &name) { return size_t(std::stoul(name.substr(name.rfind('_') + 1))); };
			return together[number(a) * size_t(count) + number(b)] != 0;
		};
		const std::vector<LiveryOverlap> list = livery_overlaps(sections, possible, &shared);
		std::copy(shared.begin(), shared.end(), map);
		for (size_t i = 0; i < list.size() && i < size_t(limit); ++i)
		{
			const LiveryOverlap &o = list[i];
			overlaps[i] = {int(o.a), int(o.b), int(o.texels), int(o.region_a), int(o.region_b), o.mirrored_a, o.mirrored_b,
				{float(o.lo[0]), float(1 - o.hi[1])}, {float(o.hi[0]), float(1 - o.lo[1])}, float(o.offset / k)};
		}
		return int(list.size());
	}
	catch (const std::exception &)
	{
		return -1;
	}
}
