// The unwrap of the Blender toolkit for the livery (nfsplus_toolkit/livery.py), a part of nfsplus_dds.dll. It
// unrolls the faces of one view of the wrap: the areas that the view sees well stay at their place in the flat view, and
// the areas that turn away (the sides of a bumper, a shoulder) unroll beside them with no stretch. The unwraps of the stock
// cars look like this.
//
// The method: each face turns by the shortest way into the plane of the view. A sparse linear system finds the points that
// fit all turned faces best. Then some rounds turn each face to its place in the last result and solve again ("as rigid as
// possible").
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <map>
#include <numeric>
#include <unordered_map>
#include <vector>

namespace
{
	using V2 = std::array<double, 2>;
	using V3 = std::array<double, 3>;

	constexpr double kAnchor = 0.5;    // m: a face that moves this far from its flat place costs as much as a stretch of 100 %
	constexpr int kRounds = 12;        // the rounds after the first solution
	constexpr int kSteps = 60;         // the steps of the solver in each round
	constexpr int kFirstSteps = 600;   // the steps for the first solution
	constexpr double kGap = 0.012;     // m: two pieces with a smaller gap move together
	constexpr double kTie = 0.05;      // the weight of such a tie. An edge between two faces with equal sides has 0.58
	constexpr double kSmooth = 0.6428; // the cosine of 50 degrees: a sharper edge is the end of a panel
	constexpr double kBack = -0.5;     // a face that looks away more than this folds back, with a small weight
	constexpr double kWeak = 0.1;

	V3 sub(const V3 &a, const V3 &b) { return {a[0] - b[0], a[1] - b[1], a[2] - b[2]}; }
	V3 cross(const V3 &a, const V3 &b) { return {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]}; }
	double dot(const V3 &a, const V3 &b) { return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]; }

	// The look, and the u and the v of each view, as views.flat(): x left, -y front, z up. 1 top, 2 left, 3 right, 4 front, 5 rear.
	const V3 kViews[6][3] = {{}, {{0, 0, 1}, {0, 1, 0}, {-1, 0, 0}}, {{1, 0, 0}, {0, 1, 0}, {0, 0, 1}}, {{-1, 0, 0}, {0, 1, 0}, {0, 0, -1}},
		{{0, -1, 0}, {1, 0, 0}, {0, 0, 1}}, {{0, 1, 0}, {-1, 0, 0}, {0, 0, 1}}};

	struct Groups
	{
		std::vector<int> parent;
		explicit Groups(size_t n) : parent(n) { std::iota(parent.begin(), parent.end(), 0); }
		int root(int i)
		{
			while (parent[size_t(i)] != i)
				i = parent[size_t(i)] = parent[size_t(parent[size_t(i)])];
			return i;
		}
		void join(int a, int b) { parent[size_t(root(a))] = root(b); }
	};

	// The part of each corner in the point of a triangle that is nearest to p. Returns the square of the distance.
	double nearest(const V3 &p, const V3 &a, const V3 &b, const V3 &c, std::array<double, 3> &part)
	{
		const V3 ab = sub(b, a), ac = sub(c, a), ap = sub(p, a), bp = sub(p, b), cp = sub(p, c);
		const double d1 = dot(ab, ap), d2 = dot(ac, ap), d3 = dot(ab, bp), d4 = dot(ac, bp), d5 = dot(ab, cp), d6 = dot(ac, cp);
		const double va = d3 * d6 - d5 * d4, vb = d5 * d2 - d1 * d6, vc = d1 * d4 - d3 * d2;
		auto share = [](double x, double y) { return x + y > 1e-30 ? x / (x + y) : 0.0; };
		if (d1 <= 0 && d2 <= 0)
			part = {1, 0, 0};
		else if (d3 >= 0 && d4 <= d3)
			part = {0, 1, 0};
		else if (d6 >= 0 && d5 <= d6)
			part = {0, 0, 1};
		else if (vc <= 0 && d1 >= 0 && d3 <= 0)
			part[1] = share(d1, -d3), part[0] = 1 - part[1], part[2] = 0;
		else if (vb <= 0 && d2 >= 0 && d6 <= 0)
			part[2] = share(d2, -d6), part[0] = 1 - part[2], part[1] = 0;
		else if (va <= 0 && d4 - d3 >= 0 && d5 - d6 >= 0)
			part[2] = share(d4 - d3, d5 - d6), part[1] = 1 - part[2], part[0] = 0;
		else
		{
			const double sum = va + vb + vc;
			part = {va / sum, vb / sum, vc / sum};
		}
		V3 d = p;
		for (size_t i = 0; i < 3; ++i)
			d[i] -= part[0] * a[i] + part[1] * b[i] + part[2] * c[i];
		return dot(d, d);
	}

	struct Matrix  // symmetric: the diagonal, and the negative values beside it
	{
		std::vector<double> diagonal, value;
		std::vector<int> start, column;
		void times(const std::vector<V2> &x, std::vector<V2> &out) const
		{
			for (size_t i = 0; i < diagonal.size(); ++i)
			{
				double a = diagonal[i] * x[i][0], b = diagonal[i] * x[i][1];
				for (int k = start[i]; k < start[i + 1]; ++k)
				{
					const V2 &q = x[size_t(column[size_t(k)])];
					a -= value[size_t(k)] * q[0];
					b -= value[size_t(k)] * q[1];
				}
				out[i] = {a, b};
			}
		}
	};

	// The conjugate gradients with the diagonal, for both coordinates at the same time.
	void solve(const Matrix &m, const std::vector<V2> &b, std::vector<V2> &x, int steps)
	{
		const size_t n = b.size();
		std::vector<V2> r(n), z(n), p(n), q(n);
		m.times(x, q);
		V2 rz = {}, stop = {};
		for (size_t i = 0; i < n; ++i)
			for (size_t a = 0; a < 2; ++a)
			{
				r[i][a] = b[i][a] - q[i][a];
				p[i][a] = z[i][a] = r[i][a] / m.diagonal[i];
				rz[a] += r[i][a] * z[i][a];
				stop[a] += b[i][a] * b[i][a] / m.diagonal[i];
			}
		for (int step = 0; step < steps && (rz[0] > 1e-12 * stop[0] || rz[1] > 1e-12 * stop[1]); ++step)
		{
			m.times(p, q);
			V2 pq = {}, next = {};
			for (size_t i = 0; i < n; ++i)
				for (size_t a = 0; a < 2; ++a)
					pq[a] += p[i][a] * q[i][a];
			const V2 go = {rz[0] / std::max(pq[0], 1e-30), rz[1] / std::max(pq[1], 1e-30)};
			for (size_t i = 0; i < n; ++i)
				for (size_t a = 0; a < 2; ++a)
				{
					x[i][a] += go[a] * p[i][a];
					r[i][a] -= go[a] * q[i][a];
					z[i][a] = r[i][a] / m.diagonal[i];
					next[a] += r[i][a] * z[i][a];
				}
			for (size_t i = 0; i < n; ++i)
				for (size_t a = 0; a < 2; ++a)
					p[i][a] = z[i][a] + next[a] / std::max(rz[a], 1e-30) * p[i][a];
			rz = next;
		}
	}
}

// points: 3 for each point (m, the frame of Blender). object: the number of the object of each point. indices: 3 for each
// triangle. view: 1 to 5. together: objects x objects bytes, 0: the options never show the two objects together. out: 2 for each point, in
// m in the frame of the flat view. A point with no triangle keeps its flat place. Returns 0, or -1.
extern "C" __declspec(dllexport) int nfsplus_unroll(int count, const double *points, const int *object, int triangles, const int *indices,
	int view, int objects, const uint8_t *together, double *out)
{
	if (view < 1 || view > 5)
		return -1;
	try
	{
		const V3 &look = kViews[view][0], &right = kViews[view][1], &up = kViews[view][2];
		// One point for all points of an object at the same place.
		std::vector<int> id(static_cast<size_t>(count), -1), owner;
		std::vector<V3> place;
		{
			std::map<std::array<int64_t, 4>, int> at;
			for (size_t i = 0; i < 3 * size_t(triangles); ++i)
			{
				const size_t v = size_t(indices[i]);
				if (id[v] >= 0)
					continue;
				const V3 p = {points[3 * v], points[3 * v + 1], points[3 * v + 2]};
				const auto [it, fresh] = at.try_emplace({object[v], std::llround(p[0] * 1e4), std::llround(p[1] * 1e4), std::llround(p[2] * 1e4)}, int(place.size()));
				if (fresh)
				{
					place.push_back(p);
					owner.push_back(object[v]);
				}
				id[v] = it->second;
			}
		}
		const size_t n = place.size();
		std::vector<V2> flat(n);
		for (size_t i = 0; i < n; ++i)
			flat[i] = {dot(place[i], right), dot(place[i], up)};

		struct Face
		{
			std::array<int, 3> v;
			V3 normal;
			double area;
			std::array<double, 3> cot;
			std::array<V2, 3> edge;  // the turned edges, each against its corner
		};
		std::vector<Face> faces;
		for (size_t t = 0; t < size_t(triangles); ++t)
		{
			Face f = {{id[size_t(indices[3 * t])], id[size_t(indices[3 * t + 1])], id[size_t(indices[3 * t + 2])]}, {}, 0, {}, {}};
			f.normal = cross(sub(place[size_t(f.v[1])], place[size_t(f.v[0])]), sub(place[size_t(f.v[2])], place[size_t(f.v[0])]));
			const double twice = std::sqrt(dot(f.normal, f.normal));
			if (twice < 1e-9)
				continue;
			for (double &a : f.normal)
				a /= twice;
			f.area = twice / 2;
			faces.push_back(f);
		}
		// The side of each smooth panel: does its winding look at the view or away. Thus a panel with wrong normals does not turn over.
		Groups panels(faces.size()), pieces(n);
		{
			std::vector<std::array<int, 3>> edges;  // the two points, the face
			edges.reserve(3 * faces.size());
			for (size_t t = 0; t < faces.size(); ++t)
				for (size_t c = 0; c < 3; ++c)
				{
					const int a = faces[t].v[c], b = faces[t].v[(c + 1) % 3];
					edges.push_back({std::min(a, b), std::max(a, b), int(t)});
					pieces.join(a, b);
				}
			std::sort(edges.begin(), edges.end());
			for (size_t i = 1; i < edges.size(); ++i)
				if (edges[i][0] == edges[i - 1][0] && edges[i][1] == edges[i - 1][1] &&
					dot(faces[size_t(edges[i][2])].normal, faces[size_t(edges[i - 1][2])].normal) > kSmooth)
					panels.join(edges[i][2], edges[i - 1][2]);
		}
		std::vector<double> side(faces.size());
		for (size_t t = 0; t < faces.size(); ++t)
		{
			const double seen = dot(faces[t].normal, look);
			side[size_t(panels.root(int(t)))] += faces[t].area * seen * std::fabs(seen);
		}

		// A vector near a face, after the shortest turn of the face to the look.
		auto turned = [&](const Face &f, const V3 &e) -> V2 {
			const V3 axis = cross(f.normal, look), side_way = cross(axis, e);
			const double seen = dot(f.normal, look), along = dot(axis, e) / std::max(1 + seen, 0.2);
			V3 t;
			for (size_t a = 0; a < 3; ++a)
				t[a] = e[a] * seen + side_way[a] + axis[a] * along;
			return {dot(t, right), dot(t, up)};
		};
		std::vector<double> anchor(n, 1e-7);
		std::vector<std::array<int, 2>> pairs;  // the edges and the ties, with their weight
		std::vector<double> weights;
		for (size_t t = 0; t < faces.size(); ++t)
		{
			Face &f = faces[t];
			if (side[size_t(panels.root(int(t)))] < 0)
				f.normal = {-f.normal[0], -f.normal[1], -f.normal[2]};
			double seen = dot(f.normal, look);
			const bool back = seen < kBack;
			if (back)
				f.normal = {-f.normal[0], -f.normal[1], -f.normal[2]}, seen = -seen;
			std::array<V3, 3> edge;
			for (size_t c = 0; c < 3; ++c)
			{
				edge[c] = sub(place[size_t(f.v[(c + 2) % 3])], place[size_t(f.v[(c + 1) % 3])]);
				f.edge[c] = turned(f, edge[c]);
			}
			for (size_t c = 0; c < 3; ++c)
			{
				f.cot[c] = std::clamp(-dot(edge[(c + 1) % 3], edge[(c + 2) % 3]) / (2 * f.area), 0.02, 20.0) * (back ? kWeak : 1) / 2;
				pairs.push_back({f.v[(c + 1) % 3], f.v[(c + 2) % 3]});
				weights.push_back(f.cot[c]);
				anchor[size_t(f.v[c])] += f.area / 3 * std::pow(std::clamp(seen, 0.0, 1.0), 4) / (kAnchor * kAnchor);
			}
		}
		// The ties: each point holds the nearest face of another piece, with the distance that they have on the car. The candidates are the
		// faces of the nearest point, and the large faces that are near.
		struct Tie
		{
			int point, face;
			std::array<double, 3> weight;
			std::array<V2, 3> way;  // from the point to each corner, turned as the face
		};
		std::vector<Tie> ties;
		{
			std::vector<int> piece(n), first(n + 1), around(3 * faces.size());
			for (size_t i = 0; i < n; ++i)
				piece[i] = pieces.root(int(i));
			for (const Face &f : faces)
				for (const int v : f.v)
					++first[size_t(v) + 1];
			for (size_t i = 0; i < n; ++i)
				first[i + 1] += first[i];
			{
				std::vector<int> next(first.begin(), first.end() - 1);
				for (size_t t = 0; t < faces.size(); ++t)
					for (const int v : faces[t].v)
						around[size_t(next[size_t(v)]++)] = int(t);
			}
			auto key = [](const V3 &p, double cell, int x, int y, int z) {
				return (int64_t(std::floor(p[0] / cell)) + x) * 73856093ll ^ (int64_t(std::floor(p[1] / cell)) + y) * 19349663ll ^ (int64_t(std::floor(p[2] / cell)) + z) * 83492791ll;
			};
			// A point on a large face each kGap at the most: thus the nearest one is not farther than 2 kGap.
			std::unordered_map<int64_t, std::vector<int>> cells, large;
			for (size_t i = 0; i < n; ++i)
				cells[key(place[i], kGap, 0, 0, 0)].push_back(int(i));
			for (size_t t = 0; t < faces.size(); ++t)
			{
				const V3 &a = place[size_t(faces[t].v[0])], &b = place[size_t(faces[t].v[1])], &c = place[size_t(faces[t].v[2])];
				const V3 ab = sub(b, a), bc = sub(c, b), ca = sub(a, c);
				const double longest = std::sqrt(std::max({dot(ab, ab), dot(bc, bc), dot(ca, ca)}));
				if (longest <= kGap)
					continue;
				const int steps = std::min(int(std::ceil(longest / kGap)), 400);
				for (int i = 0; i <= steps; ++i)
					for (int j = 0; i + j <= steps; ++j)
					{
						V3 p;
						for (size_t x = 0; x < 3; ++x)
							p[x] = a[x] + ab[x] * i / steps - ca[x] * j / steps;
						std::vector<int> &list = large[key(p, 2 * kGap, 0, 0, 0)];
						if (list.empty() || list.back() != int(t))
							list.push_back(int(t));
					}
			}
			std::vector<int> tested(faces.size(), -1);
			for (size_t i = 0; i < n; ++i)
			{
				auto other = [&](int j) {
					return piece[size_t(j)] != piece[i] && (!together || together[size_t(owner[i]) * size_t(objects) + size_t(owner[size_t(j)])]);
				};
				auto walk = [&](const std::unordered_map<int64_t, std::vector<int>> &map, double cell, auto &&each) {
					for (int x = -1; x <= 1; ++x)
						for (int y = -1; y <= 1; ++y)
							for (int z = -1; z <= 1; ++z)
								if (const auto it = map.find(key(place[i], cell, x, y, z)); it != map.end())
									for (const int j : it->second)
										each(j);
				};
				double best = kGap * kGap;
				int to = -1, face = -1;
				walk(cells, kGap, [&](int j) {
					const V3 d = sub(place[i], place[size_t(j)]);
					if (const double far = dot(d, d); far < best && other(j))
						best = far, to = j;
				});
				std::array<double, 3> part = {};
				best *= 1.0001;
				auto test = [&](int t) {
					if (tested[size_t(t)] == int(i))
						return;
					tested[size_t(t)] = int(i);
					const std::array<int, 3> &v = faces[size_t(t)].v;
					if (!other(v[0]))
						return;
					std::array<double, 3> found;
					if (const double far = nearest(place[i], place[size_t(v[0])], place[size_t(v[1])], place[size_t(v[2])], found); far < best)
						best = far, face = t, part = found;
				};
				if (to >= 0)
					for (int k = first[size_t(to)]; k < first[size_t(to) + 1]; ++k)
						test(around[size_t(k)]);
				walk(large, 2 * kGap, test);
				if (face < 0)
					continue;
				const Face &f = faces[size_t(face)];
				Tie tie = {int(i), face, {}, {}};
				for (size_t c = 0; c < 3; ++c)
				{
					tie.weight[c] = kTie * std::max(part[c], 1e-3);
					tie.way[c] = turned(f, sub(place[size_t(f.v[c])], place[i]));
					pairs.push_back({int(i), f.v[c]});
					weights.push_back(tie.weight[c]);
				}
				ties.push_back(tie);
			}
		}

		Matrix m;
		m.start.assign(n + 1, 0);
		for (const auto &p : pairs)
			++m.start[size_t(p[0]) + 1], ++m.start[size_t(p[1]) + 1];
		for (size_t i = 0; i < n; ++i)
			m.start[i + 1] += m.start[i];
		m.column.resize(2 * pairs.size());
		m.value.resize(2 * pairs.size());
		m.diagonal = anchor;
		{
			std::vector<int> next(m.start.begin(), m.start.end() - 1);
			for (size_t i = 0; i < pairs.size(); ++i)
				for (size_t e = 0; e < 2; ++e)
				{
					const size_t a = size_t(pairs[i][e]), k = size_t(next[a]++);
					m.column[k] = pairs[i][1 - e];
					m.value[k] = weights[i];
					m.diagonal[a] += weights[i];
				}
		}
		std::vector<V2> u = flat, b(n), turn(faces.size());
		for (int round = 0; round <= kRounds; ++round)
		{
			for (size_t i = 0; i < n; ++i)
				b[i] = {anchor[i] * flat[i][0], anchor[i] * flat[i][1]};
			for (size_t t = 0; t < faces.size(); ++t)
			{
				const Face &f = faces[t];
				double x = 1, y = 0;
				if (round)  // the nearest turn of the face to its last picture
				{
					x = 0;
					for (size_t c = 0; c < 3; ++c)
					{
						const V2 &from = u[size_t(f.v[(c + 1) % 3])], &to = u[size_t(f.v[(c + 2) % 3])];
						const double dx = to[0] - from[0], dy = to[1] - from[1];
						x += f.cot[c] * (dx * f.edge[c][0] + dy * f.edge[c][1]);
						y += f.cot[c] * (dy * f.edge[c][0] - dx * f.edge[c][1]);
					}
					const double length = std::max(std::hypot(x, y), 1e-15);
					x /= length, y /= length;
				}
				turn[t] = {x, y};
				for (size_t c = 0; c < 3; ++c)
				{
					const V2 e = {f.cot[c] * (f.edge[c][0] * x - f.edge[c][1] * y), f.cot[c] * (f.edge[c][0] * y + f.edge[c][1] * x)};
					V2 &from = b[size_t(f.v[(c + 1) % 3])], &to = b[size_t(f.v[(c + 2) % 3])];
					for (size_t a = 0; a < 2; ++a)
						from[a] -= e[a], to[a] += e[a];
				}
			}
			for (const Tie &tie : ties)
			{
				const V2 &way = turn[size_t(tie.face)];
				for (size_t c = 0; c < 3; ++c)
				{
					const V2 e = {tie.weight[c] * (tie.way[c][0] * way[0] - tie.way[c][1] * way[1]), tie.weight[c] * (tie.way[c][0] * way[1] + tie.way[c][1] * way[0])};
					V2 &from = b[size_t(tie.point)], &to = b[size_t(faces[size_t(tie.face)].v[c])];
					for (size_t a = 0; a < 2; ++a)
						from[a] -= e[a], to[a] += e[a];
				}
			}
			solve(m, b, u, round ? kSteps : kFirstSteps);
		}
		for (size_t v = 0; v < size_t(count); ++v)
		{
			const V3 p = {points[3 * v], points[3 * v + 1], points[3 * v + 2]};
			const V2 q = id[v] >= 0 ? u[size_t(id[v])] : V2{dot(p, right), dot(p, up)};
			if (!std::isfinite(q[0]) || !std::isfinite(q[1]))
				return -1;
			out[2 * v] = q[0], out[2 * v + 1] = q[1];
		}
		return 0;
	}
	catch (const std::exception &)
	{
		return -1;
	}
}
