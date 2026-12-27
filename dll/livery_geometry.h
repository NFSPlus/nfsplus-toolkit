#pragma once

// The small parts that the rules of the wrap (livery_layout.cpp) and the images of the layout share.
#include "livery_layout.h"

#include <algorithm>
#include <cmath>
#include <map>

namespace livery
{
using V2 = std::array<double, 2>;
using V3 = std::array<double, 3>;

// One number for the vertices with the same position, and with uv also the same UV 2: the packer splits the vertices
// at the seams of the normals and of the other UV sets.
inline std::vector<uint32_t> weld(const LiverySection &s, bool uv)
{
	std::map<std::array<int64_t, 5>, uint32_t> at;
	std::vector<uint32_t> out(s.pos.size());
	for (uint32_t i = 0; i < out.size(); ++i)
	{
		std::array<int64_t, 5> key = {};
		for (size_t k = 0; k < 3; ++k)
			key[k] = std::llround(s.pos[i][k] * 1e5);
		if (uv)
			for (size_t k = 0; k < 2; ++k)
				key[3 + k] = std::llround(s.uv[i][k] * 8192);
		out[i] = at.try_emplace(key, uint32_t(at.size())).first->second;
	}
	return out;
}

inline double uv_area(const LiverySection &s, size_t t)
{
	const V2 &a = s.uv[s.indices[3 * t]], &b = s.uv[s.indices[3 * t + 1]], &c = s.uv[s.indices[3 * t + 2]];
	return std::fabs((b[0] - a[0]) * (c[1] - a[1]) - (c[0] - a[0]) * (b[1] - a[1])) / 2;
}

inline constexpr double kFlat = 5e-13;  // a triangle with no area in UV 2: the bake draws nothing

// Calls texel(x, y, b0, b1, b2) for each texel with its center in the triangle (the weights of the corners).
template <typename F>
void rasterize(const V2 &a, const V2 &b, const V2 &c, int size, F &&texel)
{
	const double ax = a[0] * size - 0.5, ay = a[1] * size - 0.5, bx = b[0] * size - 0.5, by = b[1] * size - 0.5,
				 cx = c[0] * size - 0.5, cy = c[1] * size - 0.5;
	const double det = (bx - ax) * (cy - ay) - (cx - ax) * (by - ay);
	if (!std::isfinite(det) || std::fabs(det) < 1e-12)
		return;
	const int x0 = int(std::clamp(std::ceil(std::min({ax, bx, cx})), 0.0, double(size))),
			  x1 = int(std::clamp(std::floor(std::max({ax, bx, cx})), -1.0, double(size - 1))),
			  y0 = int(std::clamp(std::ceil(std::min({ay, by, cy})), 0.0, double(size))),
			  y1 = int(std::clamp(std::floor(std::max({ay, by, cy})), -1.0, double(size - 1)));
	for (int y = y0; y <= y1; ++y)
		for (int x = x0; x <= x1; ++x)
		{
			const double b1 = ((x - ax) * (cy - ay) - (cx - ax) * (y - ay)) / det, b2 = ((bx - ax) * (y - ay) - (x - ax) * (by - ay)) / det;
			if (b1 >= 0 && b2 >= 0 && b1 + b2 <= 1)
				texel(x, y, 1 - b1 - b2, b1, b2);
		}
}
}
