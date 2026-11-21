"""Extract unreviewed archive-image OCR locally, preserving image coordinates."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
from datetime import datetime, timezone
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'prototype'))
from ocr_engine import WindowsOcrEngine

TILE_HEIGHT = 2000
OVERLAP = 200
VERSION = 1

def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()

def tile_ranges(height):
    top = 0
    while top < height:
        bottom = min(top + TILE_HEIGHT, height)
        yield top, bottom
        if bottom == height:
            break
        top = bottom - OVERLAP

def same_location(a, b, overlap_top, overlap_bottom):
    ax, ay, aw, ah = a['box']; bx, by, bw, bh = b['box']
    # Only compare boxes actually in the overlap, and with substantial geometric intersection.
    if ay + ah <= overlap_top or by + bh <= overlap_top or ay >= overlap_bottom or by >= overlap_bottom:
        return False
    intersection = max(0, min(ax+aw, bx+bw)-max(ax,bx)) * max(0, min(ay+ah,by+bh)-max(ay,by))
    return intersection > 0 and intersection / min(aw*ah, bw*bh) >= 0.5

def merge_tile_lines(tiles):
    kept = []
    previous = []
    for tile in tiles:
        current = tile['lines']
        if previous:
            lo, hi = tile['top'], min(tile['bottom'], tiles[tile['index']-1]['bottom'])
            current = [line for line in current if not any(same_location(line, old, lo, hi) for old in previous)]
        kept.extend(current)
        # Compare against the actual immediately preceding tile, including its duplicates.
        previous = tile['lines']
    return sorted(kept, key=lambda line: (line['box'][1], line['box'][0]))

def result_path(output, page, image):
    key = hashlib.sha256((page['url'] + '\0' + image['url']).encode('utf-8')).hexdigest()
    return output / 'images' / (key + '.json')

def process_image(engine, page, image, output):
    dest = result_path(output, page, image)
    actual_hash = sha256(image['path'])
    if actual_hash.lower() != image['sha256'].lower():
        raise ValueError('Source SHA256 does not match manifest')
    if dest.exists():
        try:
            old = json.loads(dest.read_text(encoding='utf-8'))
            if old.get('complete') and old.get('sha256') == actual_hash and old.get('version') == VERSION:
                return old, True
        except (OSError, ValueError):
            pass
    result = {'version': VERSION, 'page_title': page['title'], 'page_url': page['url'],
              'revision': page.get('revision'), 'collected_at_utc': page.get('collected_at_utc'),
              'image_name': image['name'], 'image_url': image['url'], 'image_path': image['path'],
              'sha256': actual_hash, 'reviewed': False, 'eligible_for_model': False,
              'complete': False, 'tiles': [], 'lines': [], 'errors': []}
    try:
        with Image.open(image['path']) as im:
            result['width'], result['height'] = im.size
            if im.size != (image['width'], image['height']):
                raise ValueError('Image dimensions do not match manifest')
            if im.width > 2600:
                raise ValueError('Image width exceeds unscaled OCR limit of 2600 pixels')
            for idx, (top, bottom) in enumerate(tile_ranges(im.height)):
                tile = {'index': idx, 'top': top, 'bottom': bottom, 'lines': []}
                result['tiles'].append(tile)
                try:
                    response = engine.recognize(im.crop((0, top, im.width, bottom)))
                    for line_index, detail in enumerate(response.get('line_details', [])):
                        x, y, w, h = detail['box']
                        if w > 0 and h > 0:
                            tile['lines'].append({'text': detail['text'], 'box': [x, y+top, w, h],
                                                  'tile_index': idx, 'tile_top': top,
                                                  'tile_bottom': bottom, 'line_index': line_index})
                except Exception as exc:
                    result['errors'].append({'tile_index': idx, 'top': top, 'bottom': bottom,
                                             'type': type(exc).__name__, 'message': str(exc)})
        result['lines'] = merge_tile_lines(result['tiles'])
        result['complete'] = not result['errors']
    except Exception as exc:
        result['errors'].append({'type': type(exc).__name__, 'message': str(exc)})
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix('.tmp')
    tmp.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(dest)
    return result, False

def run(manifest, output, engine):
    output.mkdir(parents=True, exist_ok=True)
    summary = {'reviewed': False, 'eligible_for_model': False, 'pages': []}
    for page in manifest['pages']:
        p = {'title': page['title'], 'url': page['url'], 'revision': page.get('revision'), 'images': []}
        summary['pages'].append(p)
        for image in page['images']:
            try:
                result, skipped = process_image(engine, page, image, output)
                p['images'].append({'name': image['name'], 'url': image['url'],
                                    'result_file': str(result_path(output, page, image).resolve()),
                                    'sha256': result['sha256'], 'complete': result['complete'],
                                    'skipped': skipped, 'line_count': len(result['lines']), 'errors': result['errors']})
                print(f"{image['name']}: {len(result['lines'])} lines, {'skipped' if skipped else 'processed'}, {len(result['errors'])} errors", flush=True)
            except Exception as exc:
                p['images'].append({'name': image.get('name'), 'url': image.get('url'), 'complete': False,
                                    'errors': [{'type': type(exc).__name__, 'message': str(exc)}]})
                print(f"{image.get('name')}: ERROR {exc}", flush=True)
    (output / 'index.json').write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding='utf-8')
    return summary

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('manifest', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding='utf-8-sig'))
    engine = WindowsOcrEngine(args.output / '.ocr-cache')
    try:
        result = run(manifest, args.output, engine)
        return int(any(not i['complete'] for p in result['pages'] for i in p['images']))
    finally:
        engine.close()

if __name__ == '__main__':
    sys.exit(main())
