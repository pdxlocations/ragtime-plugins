"""Reference-segment MUF predictions along a great circle; no host changes."""
from dataclasses import dataclass
import math
from .path_muf import centre, fetch_path_muf
from ragtime_plugin import globus


@dataclass(frozen=True)
class Segment:
    at: tuple
    home: str
    remote: str
    km: float
    mhz: float | None = None
    timestamp: int | None = None
    error: str = ''
    forecast: tuple = ()


@dataclass(frozen=True)
class Profile:
    segments: tuple


def route_geometry(home, remote):
    lat1, lon1 = map(math.radians, centre(home))
    lat2, lon2 = map(math.radians, centre(remote))
    delta = lon2 - lon1
    distance = 2 * math.asin(min(1, math.sqrt(
        math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin(delta/2)**2)))
    bearing = math.atan2(math.sin(delta)*math.cos(lat2),
                         math.cos(lat1)*math.sin(lat2)-math.sin(lat1)*math.cos(lat2)*math.cos(delta))
    return lat1, lon1, bearing, distance * 6371


def along_route(geometry, km):
    lat, lon, bearing, _ = geometry
    arc = km / 6371
    target_lat = math.asin(max(-1, min(1, math.sin(lat)*math.cos(arc) +
                                       math.cos(lat)*math.sin(arc)*math.cos(bearing))))
    target_lon = lon + math.atan2(math.sin(bearing)*math.sin(arc)*math.cos(lat),
                                  math.cos(arc)-math.sin(lat)*math.sin(target_lat))
    return math.degrees(target_lat), (math.degrees(target_lon)+180) % 360 - 180


def reference_segments(home, remote):
    geometry = route_geometry(home, remote)
    distance = geometry[3]
    if distance <= 3000:
        return ()
    count = min(7, int((distance - 3000) // 1500) + 1)
    # Keep all reference segments within the selected route. They are samples,
    # not a reconstruction of the end-to-end model's actual reflection hops.
    centres = ([distance / 2] if count == 1 else
               [1500 + (distance-3000)*i/(count-1) for i in range(count)])
    return tuple(Segment(along_route(geometry, km),
                         globus.locator_of(*along_route(geometry, km-1500)),
                         globus.locator_of(*along_route(geometry, km+1500)), km)
                 for km in centres)


def fetch_profile(home, remote, fetch=fetch_path_muf):
    from concurrent.futures import ThreadPoolExecutor
    from dataclasses import replace
    segments = reference_segments(home, remote)
    def predict(segment):
        try:
            result = fetch(segment.home, segment.remote)
            return replace(segment, mhz=result.mhz, timestamp=result.timestamp, forecast=result.forecast)
        except Exception as exc:
            return replace(segment, error=str(exc))
    with ThreadPoolExecutor(max_workers=3, thread_name_prefix='prop-segment') as pool:
        return Profile(tuple(pool.map(predict, segments)))
