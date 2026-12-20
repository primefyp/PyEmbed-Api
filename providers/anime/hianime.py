#!/usr/bin/env python3
"""
HiAnime Resolver - Standalone Version
Returns JSON with stream URL and headers
"""

import argparse
import json
import re
import ssl
import time
import traceback
import urllib.error
import urllib.request
from urllib.parse import urlencode
from bs4 import BeautifulSoup

MEGAPLAY_BASE = 'https://megaplay.buzz'
VIDWISH_BASE = 'https://vidwish.live'
MEGACLOUD_BASE = 'https://megacloud.bloggy.click'

TMDB_API_KEY = "1865f43a0549ca50d341dd9ab8b29f49"

HEADERS = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
    'Accept': '*/*',
    'Connection': 'keep-alive',
}


class HiAnimeResolver:
    def __init__(self, debug=False):
        self.debug = debug
        self.ssl_context = ssl.create_default_context()
        self.ssl_context.check_hostname = False
        self.ssl_context.verify_mode = ssl.CERT_NONE

    def log(self, message, level="INFO"):
        if self.debug or level == "ERROR":
            print(f"[{level}] {message}")

    def _fetch_url(self, url, headers=None, timeout=15, method='GET', data=None):
        merged = HEADERS.copy()
        if headers:
            merged.update(headers)
        if data:
            data = urlencode(data).encode('utf-8')
        try:
            req = urllib.request.Request(url, data=data, headers=merged, method=method)
            with urllib.request.urlopen(req, context=self.ssl_context, timeout=timeout) as resp:
                content = resp.read().decode('utf-8', errors='replace')
            return True, content, None
        except urllib.error.HTTPError as e:
            error_body = e.read().decode('utf-8', errors='replace')[:500] if e.code != 304 else ''
            return False, None, f"HTTP {e.code}: {e.reason} {error_body}"
        except urllib.error.URLError as e:
            return False, None, f"URL Error: {e.reason}"
        except Exception as e:
            return False, None, str(e)

    def _fetch_text(self, url, headers=None):
        success, content, _ = self._fetch_url(url, headers=headers)
        return content if success else None

    def _fetch_json(self, url, headers=None):
        success, content, _ = self._fetch_url(url, headers=headers)
        if not success:
            return None
        try:
            return json.loads(content)
        except Exception:
            return None

    def _get_imdb_id(self, tmdb_id, media_type):
        url = f"https://api.themoviedb.org/3/{'tv' if media_type == 'tv' else 'movie'}/{tmdb_id}/external_ids?api_key={TMDB_API_KEY}"
        data = self._fetch_json(url)
        return data.get('imdb_id') if data else None

    def _get_tmdb_show_title(self, tmdb_id, media_type):
        url = f"https://api.themoviedb.org/3/{'tv' if media_type == 'tv' else 'movie'}/{tmdb_id}?api_key={TMDB_API_KEY}"
        data = self._fetch_json(url)
        if data:
            return data.get('name') or data.get('title') or data.get('original_title')
        return None

    def _resolve_mapping(self, imdb_id, season, episode):
        if not imdb_id:
            return None
        url = f"https://id-mapping-api-malid.hf.space/api/resolve?id={imdb_id}&s={season}&e={episode}"
        data = self._fetch_json(url, headers={'User-Agent': HEADERS['User-Agent']})
        if data and not data.get('error') and data.get('mal_id'):
            return data
        return None

    def _search_mal_id(self, title, media_type):
        if not title:
            return None
        search_type = 'movie' if media_type == 'movie' else 'tv'
        query = urlencode({'q': title, 'type': search_type, 'limit': 1})
        url = f"https://api.jikan.moe/v4/anime?{query}"
        time.sleep(0.5)
        data = self._fetch_json(url)
        if data and data.get('data'):
            return data['data'][0].get('mal_id')
        return None

    def _extract_sources(self, api_url, referer, origin, server_name, stream_type):
        headers = {
            'X-Requested-With': 'XMLHttpRequest',
            'Referer': referer,
            'Origin': origin,
            'User-Agent': HEADERS['User-Agent'],
        }
        data = self._fetch_json(api_url, headers=headers)
        if not data:
            return []

        file_url = None
        if isinstance(data.get('sources'), dict):
            file_url = data['sources'].get('file')
        elif isinstance(data.get('sources'), list) and data['sources']:
            file_url = data['sources'][0].get('file')

        if not file_url:
            return []

        stream = {
            'url': file_url,
            'quality': 'Auto',
            'type': 'hls',
            'headers': {
                'User-Agent': HEADERS['User-Agent'],
                'Referer': f'{origin}/',
                'Origin': origin,
            },
            'server': f'HiAnime [{server_name}] ({stream_type.upper()})',
        }

        tracks = data.get('tracks', [])
        if isinstance(tracks, list):
            subtitles = [
                {
                    'url': t['file'],
                    'name': t.get('label', 'English'),
                    'language': (t.get('label') or 'en')[:3].lower(),
                }
                for t in tracks
                if isinstance(t, dict) and t.get('file') and t.get('kind') == 'captions'
            ]
            if subtitles:
                stream['subtitles'] = subtitles

        return [stream]

    def _scrape_type(self, mal_id, episode, stream_type):
        streams = []
        mega_url = f"{MEGAPLAY_BASE}/stream/mal/{mal_id}/{episode}/{stream_type}"

        html = self._fetch_text(mega_url, headers={'Referer': mega_url})
        if not html:
            return []

        soup = BeautifulSoup(html, 'html.parser')
        player = soup.select_one('div.fix-area#megaplay-player')
        if not player:
            return []

        data_id = player.get('data-id')
        real_id = player.get('data-realid')

        if data_id:
            api_url = f"{MEGAPLAY_BASE}/stream/getSources?id={data_id}&id={data_id}"
            streams.extend(
                self._extract_sources(api_url, mega_url, MEGAPLAY_BASE, 'MegaPlay', stream_type)
            )

        if real_id:
            for base, tag, slot in (
                (VIDWISH_BASE, 'Vidwish', 's-2'),
                (MEGACLOUD_BASE, 'MegaCloud', 's-3'),
            ):
                page_url = f"{base}/stream/{slot}/{real_id}/{stream_type}"
                try:
                    page_html = self._fetch_text(page_url, headers={'Referer': mega_url})
                    if not page_html:
                        continue
                    p_soup = BeautifulSoup(page_html, 'html.parser')
                    p_player = p_soup.select_one('div.fix-area#megaplay-player')
                    p_data_id = p_player.get('data-id') if p_player else None
                    if p_data_id:
                        api_url = f"{base}/stream/getSources?id={p_data_id}&id={p_data_id}"
                        streams.extend(
                            self._extract_sources(api_url, page_url, base, tag, stream_type)
                        )
                except Exception:
                    continue

        return streams

    def resolve(self, url_or_id, media_type='movie', season=None, episode=None):
        self.log("=" * 80)
        self.log(f"HiAnime Resolver Started - {media_type} ID: {url_or_id}")

        raw_id = str(url_or_id).strip()
        if raw_id.startswith('http'):
            match = re.search(r'/(?:movie|tv)/(\d+)', raw_id)
            if not match:
                return json.dumps({'status': 'error', 'message': 'Could not extract TMDB ID from URL'})
            tmdb_id = match.group(1)
            if '/tv/' in raw_id:
                media_type = 'tv'
                se_match = re.search(r'/tv/\d+/(\d+)/(\d+)', raw_id)
                if se_match:
                    season = int(se_match.group(1))
                    episode = int(se_match.group(2))
        else:
            tmdb_id = raw_id

        try:
            show_title = self._get_tmdb_show_title(tmdb_id, media_type)
            imdb_id = self._get_imdb_id(tmdb_id, media_type)

            s = 1 if media_type == 'movie' else (season if season is not None else 1)
            e = 1 if media_type == 'movie' else (episode if episode is not None else 1)

            mal_id = None
            mapped_ep = e

            if media_type == 'movie':
                mal_id = self._search_mal_id(show_title, 'movie')
                mapped_ep = 1
            else:
                mapping = self._resolve_mapping(imdb_id, s, e)
                if mapping:
                    mal_id = mapping.get('mal_id')
                    mapped_ep = mapping.get('mal_episode', e)
                if not mal_id:
                    mal_id = self._search_mal_id(show_title, 'tv')
                    mapped_ep = e

            if not mal_id:
                return json.dumps({'status': 'error', 'message': 'Could not resolve MAL ID'})

            all_streams = []
            for stype in ('sub', 'dub'):
                try:
                    all_streams.extend(self._scrape_type(mal_id, mapped_ep, stype))
                except Exception as exc:
                    self.log(f"{stype} failed: {exc}", "WARNING")

            seen = set()
            unique_streams = []
            for item in all_streams:
                url = item.get('url')
                if url and url not in seen:
                    seen.add(url)
                    unique_streams.append(item)

            if not unique_streams:
                return json.dumps({'status': 'error', 'message': 'No playable streams found'})

            return json.dumps({
                'status': 'success',
                'tmdb_id': tmdb_id,
                'playable_urls': unique_streams,
            }, indent=2)

        except Exception as exc:
            self.log(f"Error: {exc}", "ERROR")
            self.log(traceback.format_exc(), "ERROR")
            return json.dumps({'status': 'error', 'message': str(exc)})


def main():
    parser = argparse.ArgumentParser(description='HiAnime Resolver')
    parser.add_argument('url_or_id', help='TMDB ID or URL')
    parser.add_argument('--type', choices=['movie', 'tv'], default='movie')
    parser.add_argument('--season', type=int)
    parser.add_argument('--episode', type=int)
    parser.add_argument('--debug', action='store_true')
    parser.add_argument('--pretty', action='store_true')

    args = parser.parse_args()
    resolver = HiAnimeResolver(debug=args.debug)
    result_json = resolver.resolve(
        args.url_or_id,
        media_type=args.type,
        season=args.season,
        episode=args.episode,
    )

    if args.pretty:
        try:
            print(json.dumps(json.loads(result_json), indent=2))
            return
        except Exception:
            pass
    print(result_json)


if __name__ == "__main__":
    main()
