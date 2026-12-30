"""Distances, bearings and line shapes. Points are (lat, lon) unless a name says lonlat."""
import math

EARTH_M = 6371000.0


def meters(a, b):
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * EARTH_M * math.asin(min(1.0, math.sqrt(h)))


def bearing(a, b):
    k = math.cos(math.radians((a[0] + b[0]) / 2))
    return math.degrees(math.atan2((b[1] - a[1]) * k, b[0] - a[0])) % 360


def turn_angle(before, after):
    """-180..180: negative = left, positive = right."""
    return (after - before + 180) % 360 - 180


def project(p, a, b):
    """Nearest point to p on the line a-b: (meters away, fraction 0..1, point)."""
    k = math.cos(math.radians(p[0]))
    ax, ay, bx, by, px, py = a[1] * k, a[0], b[1] * k, b[0], p[1] * k, p[0]
    dx, dy = bx - ax, by - ay
    d2 = dx * dx + dy * dy
    t = 0.0 if d2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / d2))
    x, y = ax + t * dx, ay + t * dy
    return math.hypot(px - x, py - y) * math.radians(1) * EARTH_M, t, (y, x / k)


def decode_polyline(text, digits):
    """Google-style encoded line -> [[lon, lat], ...]"""
    out, i, lat, lon, scale = [], 0, 0, 0, 10 ** digits
    while i < len(text):
        for which in (0, 1):
            shift = value = 0
            while True:
                c = ord(text[i]) - 63
                i += 1
                value |= (c & 31) << shift
                shift += 5
                if c < 32:
                    break
            value = ~(value >> 1) if value & 1 else value >> 1
            if which == 0:
                lat += value
            else:
                lon += value
        out.append([lon / scale, lat / scale])
    return out
