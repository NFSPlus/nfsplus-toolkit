#include "livery_geometry.h"

#include <algorithm>
#include <cctype>
#include <cmath>
#include <map>
#include <numeric>
#include <unordered_map>

const char *const kLiveryRegionNames[kLiveryRegions] = {"none", "Top", "SideL", "SideR", "BumperF", "BumperR",
	"WindowFr", "WindowL", "WindowR", "WindowRr", "Spoiler"};

const int kLiveryCell[kLiveryRegions][2] = {{-4, 0}, {0, 0}, {1, 0}, {2, 0}, {-2, 0}, {-1, 0}, {0, 1}, {1, 1}, {2, 1}, {0, 2}, {0, -3}};

using namespace livery;

namespace
{
	V3 sub(const V3 &a, const V3 &b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }
	V3 cross(const V3 &a, const V3 &b) { return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]}; }
	double dot(const V3 &a, const V3 &b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

	struct Groups
	{
		std::vector<uint32_t> parent;
		explicit Groups(size_t n) : parent(n) { std::iota(parent.begin(), parent.end(), 0u); }
		uint32_t root(uint32_t i)
		{
			while (parent[i] != i)
				i = parent[i] = parent[parent[i]];
			return i;
		}
		void join(uint32_t a, uint32_t b) { parent[root(a)] = root(b); }
	};

	struct Island
	{
		size_t section = 0;
		std::vector<uint32_t> triangles;  // with an area in UV 2
		double area = 0, texture = 0;     // m^2, UV^2
		// The sums over the corners, each with a third of the area of its triangle: UV 2, the position, the squares and
		// the products (the fit of the island to each view).
		double w = 0, u[2] = {}, p[3] = {}, uu = 0, pp[3] = {}, up[2][3] = {};
		V3 middle = {};                   // from the center of the car
		double cost[kLiveryRegions] = {}; // the fit to the view of each region (infinite: not possible at this place)
		LiveryRegion region = kLiveryNone;
		bool anchor = false;              // a large island with a clear view
	};

	// A part of the layout for sheets_of(). group: only the parts with the same number come together. scale: the m on the car
	// for a UV unit (0: no sheet). side: 1 the picture, 2 the mirrored picture (these two do not come together), 0 not known.
	struct SheetPart
	{
		size_t section;
		const std::vector<uint32_t> *triangles;
		int group;
		double scale;
		int side;
	};

	struct Sample
	{
		V3 p;
		V2 u;
	};

	// Points on some triangles: one each 3 cm, and one for each cm at the most. A dense mesh does not take longer.
	std::vector<Sample> samples_of(const LiverySection &s, const std::vector<uint32_t> &triangles)
	{
		constexpr double kApart = 0.03, kCell = 0.01;
		std::vector<std::pair<std::array<int, 3>, Sample>> points;
		for (const uint32_t t : triangles)
		{
			const uint32_t *c = &s.indices[3 * t];
			double longest = 0;
			for (size_t i = 0; i < 3; ++i)
			{
				const V3 e = sub(s.pos[c[(i + 1) % 3]], s.pos[c[i]]);
				longest = std::max(longest, std::sqrt(dot(e, e)));
			}
			const int steps = std::clamp(int(std::ceil(longest / kApart)), 1, 100);
			for (int i = 0; i <= steps; ++i)
				for (int j = 0; i + j <= steps; ++j)
				{
					const double w[3] = {double(i) / steps, double(j) / steps, double(steps - i - j) / steps};
					Sample x = {};
					for (size_t v = 0; v < 3; ++v)
					{
						for (size_t a = 0; a < 3; ++a)
							x.p[a] += w[v] * s.pos[c[v]][a];
						for (size_t a = 0; a < 2; ++a)
							x.u[a] += w[v] * s.uv[c[v]][a];
					}
					points.push_back({{int(std::floor(x.p[0] / kCell)), int(std::floor(x.p[1] / kCell)), int(std::floor(x.p[2] / kCell))}, x});
				}
		}
		std::stable_sort(points.begin(), points.end(), [](const auto &a, const auto &b) { return a.first < b.first; });
		std::vector<Sample> out;
		for (size_t i = 0; i < points.size(); ++i)
			if (!i || points[i].first != points[i - 1].first)
				out.push_back(points[i].second);
		return out;
	}

	// The islands of one sheet: parts that are near on the car, with the same distance in UV 2, for example two panels at a
	// gap, or a layer below another one.
	Groups sheets_of(const std::vector<LiverySection> &sections, const std::vector<SheetPart> &parts)
	{
		constexpr double kNear = 0.05;        // two islands of one sheet are nearer than this on the car (m) ...
		constexpr double kStep = 0.006;       // ... and their distance in UV 2 is not larger than the one on the car (m)
		constexpr double kSheetScale = 1.1;   // the scales in one sheet differ by less than this
		struct Point
		{
			V3 p;
			V2 u;
			size_t part;
		};
		std::map<std::array<int, 4>, std::vector<Point>> cells;  // the group and the place
		auto cell_of = [](double x, double size) { return int(std::floor(x / size)); };
		for (size_t n = 0; n < parts.size(); ++n)
		{
			if (!(parts[n].scale > 0))
				continue;
			for (const Sample &x : samples_of(sections[parts[n].section], *parts[n].triangles))
				cells[{parts[n].group, cell_of(x.p[0], kNear), cell_of(x.p[1], kNear), cell_of(x.p[2], kNear)}].push_back({x.p, x.u, n});
		}
		std::map<std::pair<size_t, size_t>, std::array<size_t, 2>> votes;
		for (const auto &[key, points] : cells)
			for (int x = -1; x <= 1; ++x)
				for (int y = -1; y <= 1; ++y)
					for (int z = -1; z <= 1; ++z)
					{
						const auto other = cells.find({key[0], key[1] + x, key[2] + y, key[3] + z});
						if (other == cells.end())
							continue;
						for (const Point &a : points)
							for (const Point &b : other->second)
							{
								if (a.part >= b.part)
									continue;
								const SheetPart &p = parts[a.part], &q = parts[b.part];
								if (std::max(p.scale / q.scale, q.scale / p.scale) > kSheetScale || p.side + q.side == 3)
									continue;
								const V3 d = sub(a.p, b.p);
								const double distance = std::sqrt(dot(d, d));
								if (distance < kNear)
									++votes[{a.part, b.part}][std::hypot(a.u[0] - b.u[0], a.u[1] - b.u[1]) * p.scale < distance + kStep];
							}
					}
		Groups sheets(parts.size());
		for (const auto &[pair, count] : votes)
			if (count[1] > count[0])
				sheets.join(uint32_t(pair.first), uint32_t(pair.second));
		return sheets;
	}

	// The turn and the shift that put UV 2 on a flat view, by the least squares.
	struct Fit
	{
		double weight = 0, u[2] = {}, f[2] = {}, fu[2][2] = {};  // the sums
		double turn[2][2] = {}, angle = 0;
		bool mirrored = false;

		void add(const V2 &uv, const V2 &flat, double w)
		{
			weight += w;
			for (size_t a = 0; a < 2; ++a)
			{
				u[a] += w * uv[a], f[a] += w * flat[a];
				for (size_t b = 0; b < 2; ++b)
					fu[a][b] += w * flat[a] * uv[b];
			}
		}
		void add(const Fit &o)
		{
			weight += o.weight;
			for (size_t a = 0; a < 2; ++a)
			{
				u[a] += o.u[a], f[a] += o.f[a];
				for (size_t b = 0; b < 2; ++b)
					fu[a][b] += o.fu[a][b];
			}
		}
		// straight: a turn that is nearer than this to a quarter is a quarter.
		bool solve(double straight)
		{
			if (!(weight > 0))
				return false;
			double h[2][2];
			for (size_t a = 0; a < 2; ++a)
				for (size_t b = 0; b < 2; ++b)
					h[a][b] = fu[a][b] - f[a] * u[b] / weight;
			// The best turn, and the best turn of the mirrored picture.
			const double c1 = h[0][0] + h[1][1], s1 = h[1][0] - h[0][1], c2 = h[0][0] - h[1][1], s2 = h[1][0] + h[0][1];
			mirrored = std::hypot(c2, s2) > std::hypot(c1, s1);
			angle = mirrored ? std::atan2(s2, c2) : std::atan2(s1, c1);
			const double quarter = std::round(angle / 1.5707963267948966) * 1.5707963267948966;
			if (std::fabs(angle - quarter) < straight)
				angle = quarter;
			const double x = std::cos(angle), y = std::sin(angle);
			turn[0][0] = x, turn[1][0] = y, turn[0][1] = mirrored ? y : -y, turn[1][1] = mirrored ? -x : x;
			return true;
		}
		V2 place(const V2 &uv, double scale) const
		{
			V2 out;
			for (size_t a = 0; a < 2; ++a)
				out[a] = f[a] / weight + scale * (turn[a][0] * (uv[0] - u[0] / weight) + turn[a][1] * (uv[1] - u[1] / weight));
			return out;
		}
	};

	constexpr LiveryRegion kPaintRegions[] = {kLiveryTop, kLiverySideL, kLiverySideR, kLiveryBumperF, kLiveryBumperR};

	// The two axes of the view of a region: the top z and x, the sides z and y, the front and the rear x and y.
	std::array<int, 2> view_axes(LiveryRegion r)
	{
		if (r == kLiveryTop)
			return {2, 0};
		return r == kLiverySideL || r == kLiverySideR ? std::array<int, 2>{2, 1} : std::array<int, 2>{0, 1};
	}

	// How far the UV 2 island is from the flat view (m, the root mean square over its area): the least squares fit of the
	// island (turned or mirrored, with a fixed scale in m for a UV unit).
	double view_error(const Island &i, LiveryRegion r, double scale)
	{
		const std::array<int, 2> ax = view_axes(r);
		const double w = i.w;
		const double var_uv = i.uu / w - (i.u[0] * i.u[0] + i.u[1] * i.u[1]) / (w * w);
		double var_p = 0, h[2][2];
		for (int k = 0; k < 2; ++k)
		{
			const int a = ax[size_t(k)];
			var_p += i.pp[a] / w - i.p[a] * i.p[a] / (w * w);
			for (int j = 0; j < 2; ++j)
				h[j][k] = i.up[j][a] / w - i.u[j] * i.p[a] / (w * w);
		}
		// The sum of the singular values of a 2 x 2 matrix.
		const double f = h[0][0] * h[0][0] + h[0][1] * h[0][1] + h[1][0] * h[1][0] + h[1][1] * h[1][1];
		const double sum = std::sqrt(std::max(0.0, f + 2 * std::fabs(h[0][0] * h[1][1] - h[0][1] * h[1][0])));
		return std::sqrt(std::max(0.0, scale * scale * var_uv + var_p - 2 * scale * sum));
	}

	constexpr double kFar = 1e20;

	// One pass of the squared distance to the nearest set cell (Felzenszwalb, Huttenlocher: the lower envelope of
	// parabolas), on a row or on a column.
	void distance_pass(const double *f, double *d, int n, int stride, std::vector<int> &v, std::vector<double> &z)
	{
		int k = -1;
		for (int q = 0; q < n; ++q)
		{
			const double fq = f[q * stride];
			if (fq >= kFar)
				continue;
			double s = -kFar;
			while (k >= 0)
			{
				const int p = v[size_t(k)];
				s = ((fq + double(q) * q) - (f[p * stride] + double(p) * p)) / (2.0 * (q - p));
				if (s > z[size_t(k)])
					break;
				--k;
			}
			++k;
			v[size_t(k)] = q;
			z[size_t(k)] = k ? s : -kFar;
			z[size_t(k) + 1] = kFar;
		}
		for (int q = 0, j = 0; q < n; ++q)
		{
			if (k < 0)
			{
				d[q * stride] = kFar;
				continue;
			}
			while (z[size_t(j) + 1] < q)
				++j;
			const int p = v[size_t(j)];
			d[q * stride] = double(q - p) * (q - p) + f[p * stride];
		}
	}

	// The squared distance (in cells) from each cell of UV 2 to the nearest set cell.
	struct DistanceMap
	{
		static constexpr int kSize = 512;
		std::vector<double> d;  // empty: no set cell
		void build(const std::vector<uint8_t> &set)
		{
			constexpr int n = kSize;
			std::vector<double> rows(size_t(n) * n);
			d.resize(size_t(n) * n);
			for (size_t i = 0; i < d.size(); ++i)
				d[i] = set[i] ? 0.0 : kFar;
			std::vector<int> v(size_t(n) + 1);
			std::vector<double> z(size_t(n) + 2);
			for (int y = 0; y < n; ++y)
				distance_pass(&d[size_t(y) * n], &rows[size_t(y) * n], n, 1, v, z);
			for (int x = 0; x < n; ++x)
				distance_pass(&rows[size_t(x)], &d[size_t(x)], n, n, v, z);
		}
	};

	// The region of a pane of window glass: no region when it looks down, or has no side and no front part (a sunroof).
	LiveryRegion glass_region(const V3 &n)
	{
		const double ax = std::fabs(n[0]), az = std::fabs(n[2]);
		if (-n[1] >= std::max(ax, az) || std::max(ax, az) <= 0.1)
			return kLiveryNone;
		return ax >= az ? (n[0] > 0 ? kLiveryWindowL : kLiveryWindowR) : (n[2] > 0 ? kLiveryWindowFr : kLiveryWindowRr);
	}

	// One region for each pane of a section of window glass (the triangles that share positions), from the mean normal of
	// its faces that look out of the car. The inner glass has the UV 2 of the outer glass: no region.
	void glass_regions(const LiverySection &s, const V3 &center, std::vector<LiveryRegion> &out)
	{
		const size_t triangles = s.indices.size() / 3;
		const std::vector<uint32_t> id = weld(s, false);
		Groups groups(id.size());
		for (size_t t = 0; t < triangles; ++t)
			for (size_t c = 1; c < 3; ++c)
				groups.join(id[s.indices[3 * t + c]], id[s.indices[3 * t]]);
		std::map<uint32_t, V3> sum;
		std::vector<char> seen(triangles);
		for (size_t t = 0; t < triangles; ++t)
		{
			const uint32_t *c = &s.indices[3 * t];
			const V3 face = cross(sub(s.pos[c[1]], s.pos[c[0]]), sub(s.pos[c[2]], s.pos[c[0]]));
			const double area = std::sqrt(dot(face, face)) / 2;
			V3 n = face, middle = {};
			for (size_t a = 0; a < 3; ++a)
			{
				if (!s.normal.empty())
					n[a] = s.normal[c[0]][a] + s.normal[c[1]][a] + s.normal[c[2]][a];
				middle[a] = (s.pos[c[0]][a] + s.pos[c[1]][a] + s.pos[c[2]][a]) / 3;
			}
			if (dot(n, n) < 1e-12)
				n = face;
			const double length = std::sqrt(dot(n, n));
			seen[t] = length > 0 && dot(n, sub(middle, center)) > 0 && uv_area(s, t) > kFlat;
			if (seen[t])
				for (size_t a = 0; a < 3; ++a)
					sum[groups.root(id[c[0]])][a] += n[a] / length * area;
		}
		for (size_t t = 0; t < triangles; ++t)
		{
			const auto it = sum.find(groups.root(id[s.indices[3 * t]]));
			if (!seen[t] || it == sum.end())
				continue;
			const double length = std::sqrt(dot(it->second, it->second));
			if (length > 0)
				out[t] = glass_region({it->second[0] / length, it->second[1] / length, it->second[2] / length});
		}
	}

	// The UV 2 islands of a section of paint: the triangles that share vertices with the same position and UV 2.
	void paint_islands(const std::vector<LiverySection> &sections, size_t section, const V3 &center, std::vector<Island> &islands)
	{
		const LiverySection &s = sections[section];
		const size_t triangles = s.indices.size() / 3;
		const std::vector<uint32_t> id = weld(s, true);
		Groups groups(id.size());
		for (size_t t = 0; t < triangles; ++t)
			for (size_t c = 1; c < 3; ++c)
				groups.join(id[s.indices[3 * t + c]], id[s.indices[3 * t]]);
		std::unordered_map<uint32_t, size_t> index;
		for (size_t t = 0; t < triangles; ++t)
		{
			const double texture = uv_area(s, t);
			if (texture <= kFlat)
				continue;
			const uint32_t *c = &s.indices[3 * t];
			const auto [it, fresh] = index.try_emplace(groups.root(id[c[0]]), islands.size());
			if (fresh)
			{
				islands.emplace_back();
				islands.back().section = section;
			}
			Island &i = islands[it->second];
			const V3 face = cross(sub(s.pos[c[1]], s.pos[c[0]]), sub(s.pos[c[2]], s.pos[c[0]]));
			const double area = std::sqrt(dot(face, face)) / 2, w = std::max(area, 1e-15) / 3;
			i.triangles.push_back(uint32_t(t));
			i.area += area;
			i.texture += texture;
			for (size_t j = 0; j < 3; ++j)
			{
				const V2 &u = s.uv[c[j]];
				const V3 p = sub(s.pos[c[j]], center);
				i.w += w;
				i.uu += w * (u[0] * u[0] + u[1] * u[1]);
				for (size_t a = 0; a < 2; ++a)
					i.u[a] += w * u[a];
				for (size_t b = 0; b < 3; ++b)
				{
					i.p[b] += w * p[b];
					i.pp[b] += w * p[b] * p[b];
					for (size_t a = 0; a < 2; ++a)
						i.up[a][b] += w * u[a] * p[b];
				}
			}
		}
	}

	// The usual texture area for each m^2: the median over the texture area (the hidden faces with a small UV 2 can have
	// the larger part of the surface).
	double usual_density(const std::vector<Island> &islands)
	{
		std::vector<std::pair<double, double>> list;  // UV^2 for each m^2, UV^2
		double total = 0, part = 0;
		for (const Island &i : islands)
		{
			list.emplace_back(i.texture / std::max(i.area, 1e-12), i.texture);
			total += i.texture;
		}
		std::sort(list.begin(), list.end());
		for (const auto &[density, texture] : list)
			if ((part += texture) >= total / 2)
				return density;
		return 0;
	}
}

int livery_kind(const std::string &section)
{
	std::string l = section;
	for (char &c : l)
		c = char(std::tolower(static_cast<unsigned char>(c)));
	if (l.find("m_glass_window") != std::string::npos || l.find("m_glassopaque_window") != std::string::npos)
		return 2;
	if (l.find("m_paint") != std::string::npos || l.find("m_carpaint_") != std::string::npos || l.find("m_carbon") != std::string::npos)
		return 1;
	return 0;
}

std::vector<std::vector<LiveryRegion>> livery_regions(const std::vector<LiverySection> &sections, std::vector<std::string> &warnings)
{
	// The limits come from the painted islands of 30 stock cars.
	constexpr double kSmall = 0.1;           // less texels for each m^2 than this part of the usual value: no region
	constexpr double kAnchorTexture = 0.004;  // an anchor has more UV^2 than this ...
	constexpr double kAnchorMargin = 0.05;    // ... and its best view is better than the next one by this cost
	constexpr double kTopCost = 1.2;         // the top view loses a close result
	constexpr double kSideFrom = 0.2;        // a side piece has its middle this far from the center line (m)
	constexpr double kFarGap = 2.0;          // the largest cost of the distance to the islands of a region (m on the car)
	constexpr double kSheetPart = 2;          // the region of a sheet has this much more area than another one in the sheet
	constexpr double kWrongSideGap = 0.05;   // nearer than this to the islands of the other side: the wrong side (m)

	std::vector<std::vector<LiveryRegion>> out(sections.size());
	V3 lo{1e30, 1e30, 1e30}, hi{-1e30, -1e30, -1e30};
	V2 uv_lo{1e30, 1e30}, uv_hi{-1e30, -1e30};
	for (size_t k = 0; k < sections.size(); ++k)
	{
		out[k].assign(sections[k].indices.size() / 3, kLiveryNone);
		for (const V3 &p : sections[k].pos)
			for (size_t a = 0; a < 3; ++a)
				lo[a] = std::min(lo[a], p[a]), hi[a] = std::max(hi[a], p[a]);
		for (const V2 &u : sections[k].uv)
			for (size_t a = 0; a < 2; ++a)
				uv_lo[a] = std::min(uv_lo[a], u[a]), uv_hi[a] = std::max(uv_hi[a], u[a]);
	}
	if (lo[0] > hi[0])
		return out;
	const V3 center = {(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2};
	std::vector<Island> islands;
	for (size_t k = 0; k < sections.size(); ++k)
		if (const int kind = livery_kind(sections[k].name); kind == 2)
			glass_regions(sections[k], center, out[k]);
		else if (kind == 1)
			paint_islands(sections, k, center, islands);
	const double usual = usual_density(islands);
	if (usual <= 0)
		return out;
	const double scale = 1 / std::sqrt(usual);  // m on the car for a UV unit

	// The view that looks most like each island.
	for (Island &i : islands)
	{
		std::fill(std::begin(i.cost), std::end(i.cost), INFINITY);
		if (i.texture / std::max(i.area, 1e-12) < kSmall * usual)
			continue;
		for (size_t a = 0; a < 3; ++a)
			i.middle[a] = i.p[a] / i.w;
		double best = INFINITY, second = INFINITY;
		for (const LiveryRegion r : kPaintRegions)
		{
			if ((r == kLiverySideL && i.middle[0] <= kSideFrom) || (r == kLiverySideR && i.middle[0] >= -kSideFrom) ||
				(r == kLiveryBumperF && i.middle[2] <= 0) || (r == kLiveryBumperR && i.middle[2] >= 0))
				continue;
			const double cost = view_error(i, r, scale) / std::sqrt(std::max(i.area, 1e-12)) * (r == kLiveryTop ? kTopCost : 1.0);
			i.cost[r] = cost;
			if (cost < best)
				second = best, best = cost, i.region = r;
			else
				second = std::min(second, cost);
		}
		i.anchor = i.texture > kAnchorTexture && second - best > kAnchorMargin;
	}

	// The other islands: also the distance in UV 2 to the anchors of each region.
	constexpr int n = DistanceMap::kSize;
	const double extent = std::max({uv_hi[0] - uv_lo[0], uv_hi[1] - uv_lo[1], 1e-6}) * 1.0001, cell = extent / n;
	auto cell_of = [&](const V2 &u) {
		const int x = std::clamp(int((u[0] - uv_lo[0]) / cell), 0, n - 1), y = std::clamp(int((u[1] - uv_lo[1]) / cell), 0, n - 1);
		return size_t(y) * n + size_t(x);
	};
	auto corner = [&](const Island &i, uint32_t t, size_t c) -> const V2 & {
		const LiverySection &s = sections[i.section];
		return s.uv[s.indices[3 * t + c]];
	};
	DistanceMap maps[kLiveryRegions];
	for (const LiveryRegion r : kPaintRegions)
	{
		std::vector<uint8_t> set(size_t(n) * n);
		bool any = false;
		for (const Island &i : islands)
			if (i.anchor && i.region == r)
			{
				any = true;
				for (const uint32_t t : i.triangles)
					for (size_t c = 0; c < 3; ++c)
						set[cell_of(corner(i, t, c))] = 1;
			}
		if (any)
			maps[r].build(set);
	}
	struct WrongSide
	{
		size_t triangles = 0;
		double area = 0;
	};
	std::map<std::pair<size_t, bool>, WrongSide> wrong;  // the section, the left side of the car
	for (Island &i : islands)
	{
		if (i.anchor || i.region == kLiveryNone)
			continue;
		double gap[kLiveryRegions];
		LiveryRegion nearest = kPaintRegions[0];
		for (const LiveryRegion r : kPaintRegions)
		{
			gap[r] = INFINITY;
			if (!maps[r].d.empty())
			{
				double d = INFINITY;
				for (const uint32_t t : i.triangles)
					for (size_t c = 0; c < 3; ++c)
						d = std::min(d, maps[r].d[cell_of(corner(i, t, c))]);
				gap[r] = std::sqrt(d) * cell * scale;
			}
			if (gap[r] < gap[nearest])
				nearest = r;
		}
		// A piece of one side on the islands of the other side is a mistake in the UV 2: its place tells nothing.
		const bool left = i.middle[0] > 0;
		if (std::fabs(i.middle[0]) > kSideFrom && nearest == (left ? kLiverySideR : kLiverySideL) && gap[nearest] < kWrongSideGap)
		{
			WrongSide &w = wrong[{i.section, left}];
			w.triangles += i.triangles.size();
			w.area += i.area;
			continue;
		}
		double best = INFINITY;
		for (const LiveryRegion r : kPaintRegions)
			if (const double cost = i.cost[r] + std::min(gap[r], kFarGap); cost < best)
				best = cost, i.region = r;
	}
	for (const auto &[key, w] : wrong)
	{
		if (w.area < 0.002)
			continue;
		char line[512];
		std::snprintf(line, sizeof(line),
					  "warning: UV 2 of %s: a piece of the %s side of the car (%zu triangles) lies on the %s side of the layout. "
					  "Each decal there shows on both sides. Move its island to the other side in Blender",
					  sections[key.first].name.c_str(), key.second ? "left" : "right", w.triangles, key.second ? "right" : "left");
		warnings.push_back(line);
	}
	// A small island takes the region of its sheet: the side of a bumper that is an island of its own stays with the bumper.
	std::vector<SheetPart> parts;
	for (const Island &i : islands)
		parts.push_back({i.section, &i.triangles, 0, i.region == kLiveryNone || i.texture <= 0 ? 0 : std::sqrt(i.area / i.texture), 0});
	Groups sheets = sheets_of(sections, parts);
	std::map<uint32_t, std::array<double, kLiveryRegions>> areas;
	for (size_t n = 0; n < islands.size(); ++n)
		if (islands[n].region != kLiveryNone)
			areas[sheets.root(uint32_t(n))][islands[n].region] += islands[n].area;
	for (size_t n = 0; n < islands.size(); ++n)
		if (Island &i = islands[n]; i.region != kLiveryNone)
		{
			const auto &area = areas[sheets.root(uint32_t(n))];
			const LiveryRegion r = LiveryRegion(std::max_element(area.begin(), area.end()) - area.begin());
			if (std::isfinite(i.cost[r]) && area[r] > kSheetPart * area[i.region])
				i.region = r;
		}
	for (const Island &i : islands)
		for (const uint32_t t : i.triangles)
			out[i.section][t] = i.region;
	return out;
}

LiveryPlaces livery_places(const std::vector<LiverySection> &sections, const std::vector<std::vector<LiveryRegion>> &regions)
{
	constexpr double kSameScale = 1.05;                  // an island this near to the usual scale has the usual scale
	constexpr double kStraight = 0.0698;                 // an island that is turned by less than this has no turn (4 degrees)
	constexpr double kWorst = 1.6;                       // the largest stretch that counts (a logarithm: 5 times)
	constexpr double kLayer = 0.12;                      // a layer on a sheet is not farther than this from its own place (m) ...
	constexpr double kLayerPart = 0.1;                   // ... and more than this part of it lies on the sheet
	constexpr double kLayerCell = 0.02;                  // the cells for this test (m)
	constexpr double kFine = 0.0007;                     // a stretch of about 4.5 % does not count against the unwrap
	constexpr double kSure = 0.2;                        // the mean 4th power of the cosine to the view: from 48 degrees, the picture can seem mirrored

	LiveryPlaces out;
	out.corners.resize(sections.size());
	V3 lo{1e30, 1e30, 1e30}, hi{-1e30, -1e30, -1e30};
	for (const LiverySection &s : sections)
		for (const V3 &p : s.pos)
			for (size_t a = 0; a < 3; ++a)
				lo[a] = std::min(lo[a], p[a]), hi[a] = std::max(hi[a], p[a]);
	// The length of the car on 0.45 of the decal space, as the stock Impreza (0.104 per meter, 4.3 m).
	const double k = 0.45 / std::max(hi[2] - lo[2], 1.0);
	const V3 center = {(lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2};
	out.per_meter = k;
	// The flat view of each region, and the axis of its look.
	auto flat = [&](LiveryRegion r, const V3 &p) -> V2 {
		const double along = 0.48 - k * (p[2] - center[2]), across = 0.5 + k * (p[0] - center[0]), up = k * (p[1] - lo[1]);
		switch (r)
		{
		case kLiveryTop:
		case kLiveryWindowFr:
		case kLiveryWindowRr: return {along, across};
		case kLiverySideL:
		case kLiveryWindowL: return {along, 0.86 - up};
		case kLiverySideR:
		case kLiveryWindowR: return {along, 0.14 + up};
		case kLiveryBumperF: return {0.11 + up, across};
		case kLiveryBumperR: return {0.88 - up, across};
		default: return {0.5, 0.5};
		}
	};
	auto look = [](LiveryRegion r) -> size_t {
		return r == kLiverySideL || r == kLiverySideR || r == kLiveryWindowL || r == kLiveryWindowR ? 0 : r == kLiveryBumperF || r == kLiveryBumperR ? 2 : 1;
	};
	// The two stretches of a triangle: its map from the surface to a picture.
	auto stretches = [](const V3 &p0, const V3 &p1, const V3 &p2, const V2 &a, const V2 &b, const V2 &c) -> V2 {
		const V3 e = sub(p1, p0), f = sub(p2, p0), n = cross(e, f);
		const double length = std::sqrt(dot(e, e)), height = std::sqrt(dot(n, n)) / std::max(length, 1e-12);
		if (length < 1e-9 || height < 1e-9)
			return {1, 1};
		const double along = dot(e, f) / length;
		double j[2][2];
		for (size_t i = 0; i < 2; ++i)
		{
			j[i][0] = (b[i] - a[i]) / length;
			j[i][1] = (c[i] - a[i] - j[i][0] * along) / height;
		}
		const double sum = j[0][0] * j[0][0] + j[0][1] * j[0][1] + j[1][0] * j[1][0] + j[1][1] * j[1][1], det = std::fabs(j[0][0] * j[1][1] - j[0][1] * j[1][0]);
		const double root = std::sqrt(std::max(0.0, sum * sum / 4 - det * det));
		return {std::sqrt(sum / 2 + root), std::sqrt(std::max(0.0, sum / 2 - root))};
	};
	auto cost = [=](double stretch) {
		const double l = stretch > 1e-9 ? std::fabs(std::log(stretch)) : kWorst;
		return std::min(l, kWorst) * std::min(l, kWorst);
	};
	auto median = [](std::vector<std::pair<double, double>> &list) {  // (the value, its weight)
		std::sort(list.begin(), list.end());
		double total = 0, part = 0;
		for (const auto &x : list)
			total += x.second;
		for (const auto &x : list)
			if ((part += x.second) >= total / 2)
				return x.first;
		return 0.0;
	};

	struct Piece
	{
		size_t section;
		LiveryRegion region;
		std::vector<uint32_t> triangles;
		std::vector<std::pair<double, double>> scales;  // the m for a UV unit and the area of each triangle
		double scale = 0;
		bool good = false;                              // the unwrap is not worse than the flat view
		bool sure = false;                              // the view sees the island well: a mirrored picture is not a guess
		Fit fit;
	};
	std::vector<Piece> pieces;
	std::vector<std::pair<double, double>> all;
	for (size_t k2 = 0; k2 < sections.size(); ++k2)
	{
		const LiverySection &s = sections[k2];
		const size_t triangles = s.indices.size() / 3;
		out.corners[k2].assign(3 * triangles, V2{0.5, 0.5});
		const std::vector<uint32_t> id = weld(s, true);
		Groups groups(id.size());
		for (size_t t = 0; t < triangles; ++t)
			if (regions[k2][t] != kLiveryNone)
				for (size_t c = 1; c < 3; ++c)
					groups.join(id[s.indices[3 * t + c]], id[s.indices[3 * t]]);
		std::map<std::pair<uint32_t, int>, size_t> index;
		for (size_t t = 0; t < triangles; ++t)
		{
			if (regions[k2][t] == kLiveryNone)
				continue;
			const auto [it, fresh] = index.try_emplace({groups.root(id[s.indices[3 * t]]), int(regions[k2][t])}, pieces.size());
			if (fresh)
				pieces.push_back({k2, regions[k2][t], {}, {}, 0, false, false, {}});
			Piece &piece = pieces[it->second];
			piece.triangles.push_back(uint32_t(t));
			const uint32_t *c = &s.indices[3 * t];
			const V3 face = cross(sub(s.pos[c[1]], s.pos[c[0]]), sub(s.pos[c[2]], s.pos[c[0]]));
			const double area = std::sqrt(dot(face, face)) / 2, texture = uv_area(s, t);
			if (area > 1e-10 && texture > kFlat)
			{
				piece.scales.emplace_back(std::sqrt(area / texture), area);
				all.push_back(piece.scales.back());
			}
		}
	}
	const double usual = median(all);

	// The fit of each island alone: the faces that the view sees well give the place and the turn.
	for (Piece &piece : pieces)
	{
		const LiverySection &s = sections[piece.section];
		piece.scale = median(piece.scales);
		if (piece.scale > 0 && std::max(piece.scale / usual, usual / piece.scale) < kSameScale)
			piece.scale = usual;
		const size_t axis = look(piece.region);
		double whole = 0;
		for (const uint32_t t : piece.triangles)
		{
			const uint32_t *c = &s.indices[3 * t];
			const V3 face = cross(sub(s.pos[c[1]], s.pos[c[0]]), sub(s.pos[c[2]], s.pos[c[0]]));
			const double twice = std::sqrt(dot(face, face)), seen = std::fabs(face[axis]) / std::max(twice, 1e-15);
			for (size_t i = 0; i < 3; ++i)
				piece.fit.add(s.uv[c[i]], flat(piece.region, s.pos[c[i]]), twice * (seen * seen * seen * seen + 1e-4));
			whole += 3 * twice;
		}
		piece.sure = piece.fit.weight > kSure * whole;
		piece.good = piece.scale > 0 && piece.fit.solve(kStraight);
		if (!piece.good)
			continue;
		// The stretch of the unwrap against the one of the flat view.
		double unwrap_cost = 0, flat_cost = 0;
		for (const uint32_t t : piece.triangles)
		{
			const uint32_t *c = &s.indices[3 * t];
			const V3 face = cross(sub(s.pos[c[1]], s.pos[c[0]]), sub(s.pos[c[2]], s.pos[c[0]]));
			const double twice = std::sqrt(dot(face, face));
			if (twice < 1e-10)
				continue;
			const V2 e = stretches(s.pos[c[0]], s.pos[c[1]], s.pos[c[2]], s.uv[c[0]], s.uv[c[1]], s.uv[c[2]]);
			unwrap_cost += twice * (cost(e[0] * piece.scale) + cost(e[1] * piece.scale));
			flat_cost += twice * cost(std::fabs(face[axis]) / twice);
		}
		piece.good = unwrap_cost <= flat_cost * 1.02 + kFine * whole;
	}

	// The islands of one sheet get one fit. Thus a decal crosses the gap between two panels with no step, and two layers at
	// one place of UV 2 have the same decal.
	std::vector<SheetPart> parts;
	for (const Piece &piece : pieces)
		parts.push_back({piece.section, &piece.triangles, int(piece.region), piece.good ? piece.scale : 0, piece.sure ? piece.fit.mirrored ? 2 : 1 : 0});
	Groups sheets = sheets_of(sections, parts);
	struct Sheet
	{
		Fit fit;
		double scale = 0, largest = 0;
		LiveryRegion region = kLiveryNone;
		std::vector<size_t> pieces;
	};
	std::map<uint32_t, Sheet> found;
	for (size_t n = 0; n < pieces.size(); ++n)
		if (const Piece &piece = pieces[n]; piece.good)
		{
			Sheet &sheet = found[sheets.root(uint32_t(n))];
			sheet.fit.add(piece.fit);
			sheet.region = piece.region;
			sheet.pieces.push_back(n);
			if (piece.fit.weight > sheet.largest)
				sheet.largest = piece.fit.weight, sheet.scale = piece.scale;
		}
	std::vector<Sheet *> order;
	for (auto &[root, sheet] : found)
	{
		sheet.fit.solve(kStraight);
		order.push_back(&sheet);
	}
	// A layer that lies on a larger sheet in UV 2, with almost the same place in the view, takes the place of that sheet:
	// for example a part of the chassis some cm behind the bumper. The two share their texels.
	std::stable_sort(order.begin(), order.end(), [](const Sheet *a, const Sheet *b) { return a->fit.weight > b->fit.weight; });
	std::map<std::array<int, 3>, std::vector<const Sheet *>> covered;  // the region and the place in UV 2
	for (Sheet *sheet : order)
	{
		std::vector<V2> points;
		std::vector<std::array<int, 3>> places;
		for (const size_t n : sheet->pieces)
			for (const Sample &x : samples_of(sections[pieces[n].section], pieces[n].triangles))
			{
				points.push_back(x.u);
				places.push_back({int(sheet->region), int(std::floor(x.u[0] * usual / kLayerCell)), int(std::floor(x.u[1] * usual / kLayerCell))});
			}
		std::map<const Sheet *, std::pair<size_t, double>> below;  // the points on each larger sheet, and the sum of the distances
		for (size_t i = 0; i < points.size(); ++i)
			if (const auto it = covered.find(places[i]); it != covered.end())
				for (const Sheet *other : it->second)
				{
					const V2 p = sheet->fit.place(points[i], k * sheet->scale), q = other->fit.place(points[i], k * other->scale);
					auto &sum = below[other];
					++sum.first;
					sum.second += std::hypot(p[0] - q[0], p[1] - q[1]) / k;
				}
		const Sheet *to = nullptr;
		size_t most = size_t(double(points.size()) * kLayerPart);
		for (const auto &[other, sum] : below)
			if (sum.first > most && sum.second < kLayer * double(sum.first))
				most = sum.first, to = other;
		if (to)
			sheet->fit = to->fit, sheet->scale = to->scale;
		std::sort(places.begin(), places.end());
		places.erase(std::unique(places.begin(), places.end()), places.end());
		for (const auto &place : places)
			covered[place].push_back(sheet);
	}

	for (size_t n = 0; n < pieces.size(); ++n)
	{
		const Piece &piece = pieces[n];
		const LiverySection &s = sections[piece.section];
		++(piece.good ? out.unwrapped : out.flat);
		const Sheet *sheet = piece.good ? &found.at(sheets.root(uint32_t(n))) : nullptr;
		for (const uint32_t t : piece.triangles)
			for (size_t i = 0; i < 3; ++i)
			{
				const uint32_t v = s.indices[3 * t + i];
				out.corners[piece.section][3 * t + i] = sheet ? sheet->fit.place(s.uv[v], k * sheet->scale) : flat(piece.region, s.pos[v]);
			}
	}
	return out;
}

LiveryRegion livery_region_of(const LiverySection &s, size_t triangle, bool &drawn, bool *known)
{
	drawn = false;
	if (known)
		*known = true;
	const V2 &a = s.mask[s.indices[3 * triangle]], &b = s.mask[s.indices[3 * triangle + 1]], &c = s.mask[s.indices[3 * triangle + 2]];
	if (a == b || b == c || a == c)
		return kLiveryNone;
	const int x = int(std::floor((a[0] + b[0] + c[0]) / 3)), y = int(std::floor((a[1] + b[1] + c[1]) / 3));
	for (int r = 0; r < kLiveryRegions; ++r)
		if (kLiveryCell[r][0] == x && kLiveryCell[r][1] == y)
		{
			drawn = r != kLiveryNone;
			return LiveryRegion(r);
		}
	if (known)
		*known = false;
	return kLiveryNone;
}

std::vector<LiveryOverlap> livery_overlaps(const std::vector<LiverySection> &sections,
	const std::function<bool(const std::string &, const std::string &)> &together, std::vector<uint8_t> *map)
{
	constexpr int kSize = 2048;
	constexpr float kSamePlace = 0.0025f;  // the decal space: about 3 cm on the car
	constexpr size_t kMinTexels = 100;     // about 5 cm^2

	// The draws of each texel, as a list (the sections of the other choices of an option share the UV 2).
	constexpr uint32_t kEnd = UINT32_MAX;
	struct Draw
	{
		uint32_t next;
		uint16_t section;
		uint8_t region;
		bool mirrored;
		float place[2];
	};
	std::vector<uint32_t> first(size_t(kSize) * kSize, kEnd);
	std::vector<Draw> draws;
	std::map<std::pair<size_t, size_t>, bool> pairs;
	auto possible = [&](size_t a, size_t b) {
		if (a == b || !together)
			return true;
		const auto [it, fresh] = pairs.try_emplace({a, b}, false);
		if (fresh)
			it->second = together(sections[a].name, sections[b].name);
		return it->second;
	};
	struct Found
	{
		LiveryOverlap o;
		size_t last = SIZE_MAX, mirrored_a = 0, mirrored_b = 0;
		double offset = 0;
	};
	std::map<std::array<size_t, 4>, Found> found;  // the sections, the regions
	// The way of each region: the sign of the decal space against UV 2, by the area in UV 2.
	auto turn = [](const LiverySection &s, size_t t) {
		const uint32_t *c = &s.indices[3 * t];
		auto area = [&](const std::vector<V2> &v) {
			return (v[c[1]][0] - v[c[0]][0]) * (v[c[2]][1] - v[c[0]][1]) - (v[c[2]][0] - v[c[0]][0]) * (v[c[1]][1] - v[c[0]][1]);
		};
		const double uv = area(s.uv);
		return area(s.mask) < 0 ? -uv : uv;
	};
	double way[kLiveryRegions] = {};
	for (const LiverySection &s : sections)
		for (size_t t = 0; t < s.indices.size() / 3; ++t)
		{
			bool drawn = false;
			const LiveryRegion r = livery_region_of(s, t, drawn);
			if (const double w = turn(s, t); drawn && std::isfinite(w))
				way[r] += w;
		}
	if (map)
		map->assign(size_t(kSize) * kSize, 0);
	for (size_t k = 0; k < sections.size(); ++k)
	{
		const LiverySection &s = sections[k];
		for (size_t t = 0; t < s.indices.size() / 3; ++t)
		{
			bool drawn = false;
			const LiveryRegion r = livery_region_of(s, t, drawn);
			if (!drawn)
				continue;
			const bool mirrored = turn(s, t) * way[r] < 0;
			const uint32_t *c = &s.indices[3 * t];
			rasterize(s.uv[c[0]], s.uv[c[1]], s.uv[c[2]], kSize, [&](int x, int y, double b0, double b1, double b2) {
				const size_t texel = size_t(y) * kSize + size_t(x);
				float place[2];
				for (size_t a = 0; a < 2; ++a)
					place[a] = float(b0 * s.mask[c[0]][a] + b1 * s.mask[c[1]][a] + b2 * s.mask[c[2]][a]);
				bool have = false;
				for (uint32_t d = first[texel]; d != kEnd; d = draws[d].next)
				{
					const Draw &o = draws[d];
					const float distance = std::hypot(o.place[0] - place[0], o.place[1] - place[1]);
					if (o.region == r && distance <= kSamePlace)
					{
						have = have || o.section == k;
						continue;
					}
					if (!possible(o.section, k))
						continue;
					if (map)
						(*map)[texel] = 1;
					Found &f = found[{o.section, k, o.region, size_t(r)}];
					if (f.last == texel)
						continue;
					f.last = texel;
					const double at[2] = {(x + 0.5) / kSize, (y + 0.5) / kSize};
					for (int a = 0; a < 2; ++a)
					{
						f.o.lo[a] = f.o.texels ? std::min(f.o.lo[a], at[a]) : at[a];
						f.o.hi[a] = f.o.texels ? std::max(f.o.hi[a], at[a]) : at[a];
					}
					++f.o.texels;
					f.mirrored_a += o.mirrored;
					f.mirrored_b += mirrored;
					f.offset += distance;
				}
				if (!have)
				{
					draws.push_back({first[texel], uint16_t(k), uint8_t(r), mirrored, {place[0], place[1]}});
					first[texel] = uint32_t(draws.size() - 1);
				}
			});
		}
	}
	std::vector<LiveryOverlap> out;
	for (auto &[key, f] : found)
	{
		if (f.o.texels < kMinTexels)
			continue;
		f.o.a = key[0];
		f.o.b = key[1];
		f.o.region_a = LiveryRegion(key[2]);
		f.o.region_b = LiveryRegion(key[3]);
		f.o.offset = key[2] == key[3] ? f.offset / double(f.o.texels) : 0;
		f.o.mirrored_a = f.mirrored_a * 2 > f.o.texels;
		f.o.mirrored_b = f.mirrored_b * 2 > f.o.texels;
		out.push_back(f.o);
	}
	std::sort(out.begin(), out.end(), [](const LiveryOverlap &a, const LiveryOverlap &b) { return a.texels > b.texels; });
	return out;
}

std::string livery_overlap_text(const std::vector<LiverySection> &sections, const LiveryOverlap &o, double per_meter)
{
	const std::string &a = sections[o.a].name, &b = sections[o.b].name;
	char numbers[160];
	std::snprintf(numbers, sizeof(numbers), "%zu texels of UV 2 (Blender: u %.4f to %.4f, v %.4f to %.4f)", o.texels, o.lo[0], o.hi[0],
				  1 - o.hi[1], 1 - o.lo[1]);
	std::string line = (o.a == o.b ? a + " overlaps itself on " : a + " and " + b + " share ") + numbers + ": a decal shows at both places (" +
					   kLiveryRegionNames[o.region_a];
	if (o.region_a != o.region_b)
		line += std::string(" and ") + kLiveryRegionNames[o.region_b];
	else if (per_meter > 0)
	{
		std::snprintf(numbers, sizeof(numbers), ", about %.0f cm apart", o.offset / per_meter * 100);
		line += numbers;
	}
	line += ")";
	if (o.mirrored_a != o.mirrored_b)
		line += ". The island of " + (o.mirrored_a ? a : b) + " is mirrored, thus its picture runs the other way";
	return line + ". Move one of the islands";
}
