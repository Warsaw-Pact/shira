import json
import re
import time
from importlib.metadata import PackageNotFoundError
from importlib.metadata import version as _pkg_version
from typing import TypedDict

from requests_cache import CachedSession

from .metadata import clean_title, parse_datestring
from .tagging import Tags

# This submodule contains MusicBrainz lookup logic used by both shiradl and mbtag.

# at some point, i might have to just switch this to depend on picard itself or its submodule - i can only get so far with lookup
# acoustid fingerprinting might be a good idea
# however, even then, it's not 100% accurate...

MBArtist = TypedDict("MBArtist", { 
	"id": str,
	"name": str, 
	"sort-name": str, 
})

MBArtistCredit = TypedDict("MBArtistCredit", { 
	"name": str, 
	"sort-name": str, 
	"artist": MBArtist
})

MBRelease = TypedDict("MBRelease", {
	"id": str,
	"title": str,
	"artist-credit": list[MBArtistCredit],
	"release-group": dict[str, str],
	"date": str
})

MBRecording = TypedDict("MBRecording", {
	"id": str,
	"title": str,
	"artist-credit": list[MBArtistCredit],
	"releases": list[MBRelease]
})
 
leading_zero_re = r"(?<=\b)0+(?=[1-9])" # strips all leading zeros

# MusicBrainz usually has songs with feat. in the title without it
# look i'm not stoked about this regex but it works
title_feat_re = r"\s?(?:(ft\. \b.+\b)|(\(feat\.?[^)]+\)))"

yeet_regexes = [
	leading_zero_re,
	title_feat_re,
	r","
]

hyphens_re = r"‐|‑|‒|–|—|―|⁃|－" # non-standard hyphens


def _escape_lucene_quoted(value: str) -> str:
	return value.replace("\\", "\\\\").replace('"', '\\"')


def _escape_lucene_term(value: str) -> str:
	return re.sub(r'([+\-!(){}\[\]^"~*?:\\/]|&&|\|\|)', r"\\\1", value)


def _get_user_agent_version() -> str:
	try:
		return _pkg_version("shiradl")
	except PackageNotFoundError:
		return "0.0.0"

def normalized_compare_regex(in1: str, in2: str, strict = True, debug = False):
	"""
	compares 2 strings after normalization
	- e.g. 2:09 matches 02:09  
	- e.g. Sci-Fi matches Sci—Fi  
	:param strict: if off, it will check if in1 is a substring of in2 rather than direct comparison
	"""
	expr = [in1.lower().strip(), in2.lower().strip()]
	for i in range(len(expr)):
		for yeet_re in yeet_regexes:
			expr[i] = re.sub(yeet_re, "", expr[i])
		expr[i] = expr[i].replace("／", "/")
		expr[i] = re.sub(hyphens_re, "-", expr[i])
		expr[i] = expr[i].strip()
	
	if debug:
		print(f"e1: {in1} e2: {in2}, strict:{strict}")
		print(f"out: e1: {expr[0]} e2: {expr[1]}")

	return expr[0] == expr[1] if strict else expr[0] in expr[1]

def check_bareartist_match(artist: str, a_dict: MBArtist):
	"""fuzzy song artist (single/bare) matching"""
	return artist == a_dict["name"] or artist.lower() == a_dict["name"].lower() \
		or artist == a_dict["sort-name"] or artist.lower() == a_dict["sort-name"].lower()

def check_artist_match(artist: str, acred_list: list[MBArtistCredit]):
	"""fuzzy song artist matching (matches several artists as well)"""
	if not acred_list:
		return False
	if len(acred_list) > 1:
		# not using ARTIST_SEPARATOR here because ytmusic joins artists by &
		raw_joinphrase = acred_list[0].get("joinphrase")
		joinphrase = (str(raw_joinphrase) if raw_joinphrase is not None else "").strip() or "&"
		if joinphrase not in artist and "&" in artist:
			joinphrase = "&"
		yt_artists = [a.strip() for a in artist.split(joinphrase)]
		
		all_artists_match = True
		for yta in yt_artists:
			found_match = False
			for acred in acred_list:
				if check_bareartist_match(yta, acred["artist"]):
					found_match = True
					break
			if not found_match:
				all_artists_match = False
				break
		
		return all_artists_match
	else:
		return check_bareartist_match(artist, acred_list[0]["artist"])

def check_barealbum_match(album: str, r_dict: MBRelease):
	"""semi-strict album match checker"""
	return album == r_dict["title"] or album.replace("(Single)", "").strip() == r_dict["title"] \
		or album.lower() == r_dict["title"].lower() or album.replace("(Single)", "").strip().lower() == r_dict["title"].lower() \
		or normalized_compare_regex(album, r_dict["title"])

def check_barealbum_match2(album: str, r_dict: MBRelease):
	"""looser check_barealbum_match if title_match and artist_match are both true """
	return album in r_dict["title"] or album.replace("(Single)", "").strip() in r_dict["title"] \
		or album.lower() in r_dict["title"].lower() or album.replace("(Single)", "").strip().lower() in r_dict["title"].lower() \
		or normalized_compare_regex(album, r_dict["title"], strict=False)

def check_album_match(album: str, r_dict: MBRelease, title_match: bool, artist_match: bool):
	"""fuzzy song album matching"""
	if title_match and artist_match:
		# exception: if title & artist match, allow mbid album to be a superset (contain) album needle
		# e.g. album="Meet the Woo" would match "Meet the Woo, V.2", but not the other way around
		# this is pretty damn loose at this point but we trust in MusicBrainz API result ordering
		return check_barealbum_match2(album, r_dict)
	else:
		return check_barealbum_match(album, r_dict)

def check_title_match(title: str, r_dict: MBRecording, debug = False):
	"""fuzzy song title matching"""
	return title == r_dict["title"] or title.lower() == r_dict["title"].lower() \
		or normalized_compare_regex(title, r_dict["title"], debug=debug)

def get_mb_artistids(a_list: list[MBArtistCredit], return_single = False):
	"""get artist mbid or list of mbids"""
	if len(a_list) == 1 or return_single:
		return a_list[0]["artist"]["id"]
	else:
		return [ a["artist"]["id"] for a in a_list ]
	

class MBSong:
	"""MusicBrainz song item"""
	def __init__(
		self,
		title: str = "",
		artist: str = "",
		album: str = "",
		debug = False,
		skip_clean_title = False,
		cache_lifetime_seconds = 3600
	):
		if title == "":
			raise Exception("title is required")
		self.title = title if skip_clean_title else clean_title(title)
		self.artist = artist
		self.album = album
		self.base = "https://musicbrainz.org/ws/2"
		self.default_params = { "fmt": "json" }
		self.req = CachedSession("shira_requests_cache", expire_after=cache_lifetime_seconds, use_cache_dir=True)
		self.head = { "User-Agent": f"shiradl/{_get_user_agent_version()} ( https://github.com/Warsaw-Pact/shira )" }

		self.song_dict: MBRecording | None = None
		self.song_detail: dict | None = None
		self.artist_dict: list[MBArtistCredit] | MBArtist | None = None
		self.album_dict: MBRelease | None = None

		self.mb_releasetrackid: str | None = None # song mbid
		self.mb_releasegroupid: str | None = None # album mbid
		self.mb_artistid: str | list[str] | None = None # artist mbid
		self.debug = debug

	def _get_with_retry(self, url: str, params: dict[str, str] | None = None, max_retries: int = 4):
		"""GET a MusicBrainz URL, retrying HTTP 503 responses with Retry-After + backoff."""
		attempt = 0
		while True:
			res = self.req.get(url, params=params, headers=self.head)
			if res.status_code != 503 or attempt >= max_retries:
				return res
			headers = getattr(res, "headers", None) or {}
			retry_after = headers.get("Retry-After")
			try:
				base_delay = float(retry_after) if retry_after is not None else 1.0
			except (TypeError, ValueError):
				base_delay = 1.0
			delay = min(max(base_delay, 0.0), 10.0) + 0.5 * (attempt + 1)
			if self.debug:
				print(f"MusicBrainz 503 for {url}, retrying in {delay:.1f}s ({attempt + 1}/{max_retries})")
			time.sleep(delay)
			attempt += 1

	def fetch_song(self):
		"""
		ping mb api to get song (/recording)
		subsequently calls fetch_artist if nothing is found
		"""
		clean_t = self.title.strip()
		if not clean_t:
			return
		clauses = [_escape_lucene_term(clean_t)]
		if self.artist.strip():
			clauses.append(f'artist:"{_escape_lucene_quoted(self.artist)}"')
		if self.album.strip():
			clauses.append(f'release:"{_escape_lucene_quoted(self.album)}"')
		params = {
			"query": " AND ".join(clauses),
			**self.default_params
		}
		res = self._get_with_retry(f"{self.base}/recording", params=params)
		if self.debug:
			print(res.url, res.status_code)
			print("fetch_song query:", params["query"])
		if res.status_code and 200 <= res.status_code < 300:
			resjson = json.loads(res.text)
			self.save_song_dict(resjson.get("recordings") or [])
		else:
			raise Exception(f"fetch_song: status code {res.status_code}")

	def fetch_recording_details(self):
		"""Fetch genres, tags, and artist/work composer relations for the matched recording MBID."""
		if not self.mb_releasetrackid:
			return
		params = {
			"inc": "genres+tags+artist-rels+work-rels+work-level-rels",
			**self.default_params,
		}
		res = self._get_with_retry(f"{self.base}/recording/{self.mb_releasetrackid}", params=params)
		if self.debug:
			print(res.url, res.status_code)
		if res.status_code and 200 <= res.status_code < 300:
			self.song_detail = json.loads(res.text)
		else:
			raise Exception(f"fetch_recording_details: status code {res.status_code}")

	def extract_genres(self, limit: int = 3) -> list[str]:
		"""Extract top genres (falling back to positively voted tags) from MusicBrainz recording data."""
		source: dict = self.song_detail or (dict(self.song_dict) if self.song_dict is not None else {})
		items = source.get("genres") or []
		if not items:
			raw_tags = source.get("tags") or []
			items = [t for t in raw_tags if isinstance(t, dict) and (t.get("count") or 0) >= 0]
		sorted_items = sorted(
			(item for item in items if isinstance(item, dict) and item.get("name")),
			key=lambda item: int(item.get("count") or 0),
			reverse=True,
		)
		seen: set[str] = set()
		result: list[str] = []
		for item in sorted_items:
			name = str(item["name"]).strip()
			key = name.lower()
			if name and key not in seen:
				seen.add(key)
				result.append(name.title())
			if len(result) >= limit:
				break
		return result

	def extract_composers(self) -> list[str]:
		"""Extract composer names from recording-level and work-level MusicBrainz relations."""
		source: dict = self.song_detail or {}
		relations = source.get("relations") or []
		seen: set[str] = set()
		composers: list[str] = []

		def _add_from_relations(rel_list):
			for rel in rel_list:
				if not isinstance(rel, dict):
					continue
				rel_type = str(rel.get("type") or "").lower()
				if rel_type == "composer":
					artist = rel.get("artist") or {}
					name = str(artist.get("name") or "").strip() if isinstance(artist, dict) else ""
					key = name.lower()
					if name and key not in seen:
						seen.add(key)
						composers.append(name)

		_add_from_relations(relations)
		for rel in relations:
			if isinstance(rel, dict) and isinstance(rel.get("work"), dict):
				_add_from_relations(rel["work"].get("relations") or [])
		return composers

	def extract_copyright(self) -> str | None:
		"""Return a real copyright string if present in MusicBrainz metadata, otherwise None."""
		for source in (self.song_detail, dict(self.album_dict) if self.album_dict is not None else None):
			if isinstance(source, dict):
				raw = source.get("copyright")
				if isinstance(raw, str) and raw.strip():
					return raw.strip()
		return None

	def fetch_artist(self):
		"""ping mb api to get artist (/artist)"""
		if not self.artist.strip():
			return
		params = {
			"query": _escape_lucene_term(self.artist),
			**self.default_params
		}
		res = self._get_with_retry(f"{self.base}/artist", params=params)
		if self.debug:
			print(res.url)
			print("fetch_artist query:", params["query"])
		if res.status_code and 200 <= res.status_code < 300:
			resjson = json.loads(res.text)
			self.save_artist_dict(resjson.get("artists") or [])
		elif self.debug:
			print(f"fetch_artist: status code {res.status_code}")

	def _debug_print_track(self, track: MBRecording, titm: bool, artm: bool, albm: bool):
		if not self.debug:
			return
		print(f"matches: title:{titm}, artist:{artm}, album:{albm}")
		print(
			track["artist-credit"][0]["artist"]["name"],
			"-",
			track["title"], 
			[r["title"] for r in track["releases"]]
		)
		print()

	def save_song_dict(self, tracks: list[MBRecording]):
		"""find the most similar song"""

		if self.debug:
			with open("mb_info.json", "w", encoding="utf8") as f:
				json.dump(tracks, f, indent=4, ensure_ascii=False)
			print("looking for:")
			print("title:", self.title)
			print("artist:", self.artist)
			print("album:", self.album)

		first_artist_match: list[MBArtistCredit] | None = None
		for t in tracks:
			if ("artist-credit" not in t) or (len(t["artist-credit"]) == 0) or ("releases" not in t) or (len(t["releases"]) == 0):
				continue

			title_match = check_title_match(self.title, t, self.debug)
			artist_match = check_artist_match(self.artist, t["artist-credit"])
			matched_release: MBRelease | None = None

			if artist_match and first_artist_match is None:
				first_artist_match = t["artist-credit"]

			for a in t["releases"]:
				if check_album_match(self.album, a, title_match, artist_match):
					matched_release = a
					break

			if title_match and artist_match and matched_release is not None:
				self.mb_artistid = get_mb_artistids(t["artist-credit"])
				self.artist_dict = t["artist-credit"]
				self.mb_releasegroupid = matched_release["release-group"]["id"]
				self.album_dict = matched_release
				self.mb_releasetrackid = t["id"]
				self.song_dict = t
				self._debug_print_track(t, title_match, artist_match, True)
				break
			self._debug_print_track(t, title_match, artist_match, matched_release is not None)

		if self.song_dict is None:
			if first_artist_match is not None:
				self.mb_artistid = get_mb_artistids(first_artist_match)
				self.artist_dict = first_artist_match
			else:
				self.fetch_artist()

	def save_artist_dict(self, artists: list[MBArtist]):
		"""find most similar artist"""
		for a in artists:
			if check_bareartist_match(self.artist, a):
				self.artist_dict = a
				self.mb_artistid = a["id"]
				break

	def get_date_str(self) -> str | None:
		return_val: str | None = None
		if self.song_dict is None:
			return None
		first_date = self.song_dict.get("first-release-date")
		if isinstance(first_date, str) and first_date:
			return_val = first_date
		else:
			for r in self.song_dict["releases"]:
				rel_date = r.get("date")
				if not rel_date:
					continue
				return_val = rel_date
				break

		if return_val is not None:
			if re.match(r"^\d{8}$", return_val) or re.match(r"^\d{4}-\d{2}-\d{2}$", return_val):
				return return_val
			elif re.match(r"^\d{4}-\d{2}$", return_val):
				return return_val + "-01"
			elif re.match(r"^\d{6}$", return_val):
				return return_val + "01"
			elif re.match(r"^\d{4}$", return_val):
				return return_val + "-01-01"
			else:
				print(f"unknown date format {return_val}, skipping date metadata")
		return None

	def get_mbid_tags(self):
		"""get mbid tags with proper keys"""
		# !! make sure only supported fields are multi-value tags, otherwise auxio might crash (don't do multi-value album artists)
		first_mb_artistid = self.mb_artistid[0] if isinstance(self.mb_artistid, list) else self.mb_artistid
		
		return {
			"mb_releasetrackid": self.mb_releasetrackid,
			"mb_releasegroupid": self.mb_releasegroupid,
			"mb_artistid": self.mb_artistid,
			"mb_albumartistid": first_mb_artistid
		}


	def get_mb_tags(self):
		"""
		quickly get {title, artist, album} if it was fetched from MB,  
		otherwise all 3 will be None.  
		Does no fetching itself.
		"""
		artist = None
		if self.artist_dict is not None:
			artist = self.artist_dict[0]["artist"]["name"] if isinstance(self.artist_dict, list) else self.artist_dict["name"]
		return {
			"title": self.song_dict.get("title") if self.song_dict is not None else None,
			"artist": artist,
			"album": self.album_dict.get("title") if self.album_dict is not None else None,
		}

def musicbrainz_enrich_tags(
	tags: Tags,
	skip_encode = False,
	exclude_tags: list[str] | None = None,
	use_mbid_data = True,
	failed_reason_out: list[str] | None = None,
):
	"""takes in a tags dict, adds mbid tags and (by default) also other mb info, returns it"""
	excluded = {tag.lower() for tag in (exclude_tags or [])}
	artist_query = " & ".join(tags["artist"]) if isinstance(tags["artist"], list) else str(tags["artist"])

	mb = MBSong(title=tags["title"], artist=artist_query, album=tags["album"])
	try:
		mb.fetch_song()
	except Exception as e:
		print(f"couldn't fetch tags from musicbrainz ({e}), skipping...")
		if failed_reason_out is not None:
			failed_reason_out.append(str(e))
		return tags

	need_genre = ("genre" not in excluded) and ("genres" not in excluded)
	need_composer = "composer" not in excluded
	need_copyright = ("copyright" not in excluded) and (not tags.get("copyright"))
	if mb.mb_releasetrackid and (need_genre or need_composer or need_copyright):
		try:
			mb.fetch_recording_details()
		except Exception as e:
			print(f"couldn't fetch extended musicbrainz details ({e}), continuing with basic tags...")
			if failed_reason_out is not None:
				failed_reason_out.append(str(e))

	if use_mbid_data:
		if mb.artist_dict:
			if isinstance(mb.artist_dict, list): # TODO fix multi-value tags
				tags["artist"] = [a["artist"]["name"] for a in mb.artist_dict ]
			else: # TODO consider using mb.album_dict to get album artist?
				tags["artist"] = mb.artist_dict["name"]
			tags["albumartist"] = mb.artist_dict[0]["artist"]["name"] if isinstance(mb.artist_dict, list) else mb.artist_dict["name"]
		if mb.album_dict:
			tags["album"] = mb.album_dict["title"]
		if mb.song_dict:
			tags["title"] = mb.song_dict["title"]
			_release_date = mb.get_date_str()
			# print("mb", _release_date)
			if _release_date:
				tags["date"] = _release_date
				tags["year"] = parse_datestring(_release_date)["year"]

	if need_genre:
		genres = mb.extract_genres()
		if genres:
			tags["genre"] = genres
	if need_composer:
		composers = mb.extract_composers()
		if composers:
			tags["composer"] = composers
	if need_copyright:
		mb_copyright = mb.extract_copyright()
		if mb_copyright:
			tags["copyright"] = mb_copyright
	
	if "mb*" in excluded:
		return tags

	for key, tag in mb.get_mbid_tags().items():
		if tag is not None and key not in excluded:
			if skip_encode is False:
				encoded = [t.encode("utf-8") for t in tag] if isinstance(tag, list) else tag.encode("utf-8")
				tags[key] = encoded # type: ignore[literal-required]
			else:
				tags[key] = tag # type: ignore[literal-required]
	return tags

	