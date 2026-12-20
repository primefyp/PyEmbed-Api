#!/usr/bin/env python3
"""
Aggregate resolver - runs selected resolvers and combines valid results into a single JSON output.
"""

import json
import argparse
import importlib
import os
import sys
import traceback
from urllib.parse import urlparse

RESOLVER_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            'providers')
sys.stdout.reconfigure(encoding='utf-8')
sys.path.insert(0, RESOLVER_DIR)

RESOLVERS = [
    ('tmdb.vixsrc', 'VixSrcResolver', 'vixsrc'),
    ('tmdb.rivestream', 'RivestreamResolver', 'rivestream'),
    ('tmdb.vidrock', 'VidrockResolver', 'vidrock'),
    ('tmdb.hexa', 'HexaResolver', 'hexa'),
    ('tmdb.lookmovie', 'LookmovieResolver', 'lookmovie'),
]

MEDIA_EXTS = ('.m3u8', '.mp4', '.m4s', '.webm')
BLOCKED_EXTS = ('.htm', '.html', '.php', '.asp', '.aspx')
BLOCKED_HOSTS = ('fzmovies.net', 'www.fzmovies.net')


def is_direct_media_url(url: str) -> bool:
    if not isinstance(url, str):
        return False
    raw = url.strip()
    if not raw.startswith(('http://', 'https://')):
        return False

    try:
        parsed = urlparse(raw)
    except Exception:
        return False

    host = (parsed.hostname or '').lower()
    if not host or host in BLOCKED_HOSTS:
        return False

    path = (parsed.path or '').lower()
    if path.endswith(BLOCKED_EXTS):
        return False

    if path.endswith(MEDIA_EXTS):
        return True

    lower = raw.lower()
    if any(token in lower for token in ('.m3u8', 'playlist.m3u8', 'master.m3u8', '/hls/')):
        return True

    return False


def filter_playable_urls(playable, resolver_key='resolver'):
    if not isinstance(playable, list):
        return []

    filtered = []
    seen = set()
    for entry in playable:
        if isinstance(entry, str):
            url = entry.strip()
            item = {'url': url}
        elif isinstance(entry, dict):
            url = (entry.get('url') or '').strip()
            item = entry
        else:
            continue

        if not url or url in seen:
            continue

        if not is_direct_media_url(url):
            try:
                parsed = urlparse(url)
                host = (parsed.hostname or '').lower()
                path = parsed.path or ''
                sys.stderr.write(f"[{resolver_key}-drop] {host}{path}\n")
            except Exception:
                sys.stderr.write(f"[{resolver_key}-drop] <unparseable>\n")
            continue

        seen.add(url)
        filtered.append(item)

    return filtered


def main():
    parser = argparse.ArgumentParser(
        description='Aggregate TMDB resolver - runs selected TMDB resolvers'
    )
    parser.add_argument('url_or_id', help='TMDB ID or URL')
    parser.add_argument('--type', choices=['movie', 'tv'], default='movie',
                        help='Media type (default: movie)')
    parser.add_argument('--season', type=int, help='Season number (for TV)')
    parser.add_argument('--episode', type=int, help='Episode number (for TV)')
    parser.add_argument('--ui-cookie', help='FebBox UI token (required for ShowBox)')
    parser.add_argument('--debug', action='store_true', help='Enable debug logging')
    parser.add_argument('--pretty', action='store_true', help='Pretty print JSON output')

    args = parser.parse_args()

    aggregated = {
        'status': 'success',
        'input': {
            'url_or_id': args.url_or_id,
            'media_type': args.type,
            'season': args.season,
            'episode': args.episode,
        },
        'resolvers': {},
        'total_playable_urls': 0,
    }

    for module_path, class_name, resolver_key in RESOLVERS:
        sys.stderr.write(f"[{resolver_key}] Running...\n")

        try:
            module = importlib.import_module(module_path)
            ResolverClass = getattr(module, class_name)

            resolver_args = {'debug': args.debug}

            if resolver_key == 'showbox':
                if not args.ui_cookie:
                    aggregated['resolvers'][resolver_key] = {
                        'status': 'skipped',
                        'message': '--ui-cookie required for ShowBox resolver'
                    }
                    sys.stderr.write(f"[{resolver_key}] Skipped (no --ui-cookie)\n")
                    continue
                resolver_args['ui_cookie'] = args.ui_cookie

            resolver = ResolverClass(**resolver_args)

            if resolver_key == 'moviesdrive':
                resolve_kwargs = {
                    'tmdb_id': args.url_or_id,
                    'media_type': args.type,
                    'season': args.season,
                    'episode': args.episode,
                }
            else:
                resolve_kwargs = {
                    'url_or_id': args.url_or_id,
                    'media_type': args.type,
                    'season': args.season,
                    'episode': args.episode,
                }

            result_json = resolver.resolve(**resolve_kwargs)
            result = json.loads(result_json)

            raw_playable = result.get('playable_urls', [])
            playable = filter_playable_urls(raw_playable, resolver_key=resolver_key)
            result['playable_urls'] = playable
            if raw_playable and not playable:
                result['status'] = 'empty'
                result['message'] = 'Filtered out non-media/webpage URLs'

            aggregated['resolvers'][resolver_key] = result

            if result.get('status') == 'success' and playable:
                aggregated['total_playable_urls'] += len(playable)
                sys.stderr.write(
                    f"[{resolver_key}] OK - {len(playable)} URL(s)\n"
                )
            else:
                msg = result.get('message', 'No playable URLs')
                sys.stderr.write(f"[{resolver_key}] {msg}\n")

        except Exception as e:
            aggregated['resolvers'][resolver_key] = {
                'status': 'error',
                'message': str(e),
            }
            if args.debug:
                sys.stderr.write(
                    f"[{resolver_key}] Error: {e}\n"
                    f"{traceback.format_exc()}\n"
                )
            else:
                sys.stderr.write(f"[{resolver_key}] Error: {e}\n")

    output = json.dumps(aggregated, indent=2 if args.pretty else None, ensure_ascii=False)
    print(output)


if __name__ == '__main__':
    main()
