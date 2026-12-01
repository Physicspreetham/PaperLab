"""Job-scoped manual crop review for failed EJEE imports."""
from io import BytesIO
import hashlib
import math
import re

from PIL import Image

from importer_EJEE import app_service as service
from importer_EJEE.raster_figures import render_reviewed_crop


def review_figures(job_id):
    state = service.get_job(job_id)
    if state['status'] not in ('failed', 'interrupted') or state['phase'] != 'needs_review':
        raise ValueError('Crop review is only available for a paused crop-review job.')
    run = service.WEB / job_id
    manifest = service.read_json(run / 'manifest.json')
    progress = service.read_json(run / 'progress.json', {})
    failed = {number for number, item in progress.get('questions', {}).items() if item.get('needs_review')}
    failed.update(row['question'] for row in service.read_json(run / 'crop_reviews.json', []))
    saved = {(row['group'], row['filename'], row['source_body_sha256']): row
             for row in service.read_json(run / 'manual_crop_reviews.json', [])}
    figures = {}
    for item in manifest['items']:
        number = item['number']
        if number not in failed:
            continue
        trace = service.read_json(run / 'traces' / f'{number}.json', {})
        for message in trace.get('messages', []):
            for call in message.get('tool_calls') or []:
                if call.get('name') not in ('exact_crop', 'assisted_crop'):
                    continue
                args = call['args']
                for side in ('question', 'solution'):
                    name = args.get('output_filename', '')
                    page = args.get('page_number')
                    if (not re.fullmatch(side[0] + r'fig\d+\.png', name)
                            or not manifest.get(f'{side}_pdf') or args.get('pdf_path') != manifest[f'{side}_pdf']
                            or page not in item[f'{side}_pages']):
                        continue
                    source = item[f'{side}_rows'][item[f'{side}_pages'].index(page)]['asset_evidence']
                    key = (item['group'], name, source['body_sha256'])
                    previous = saved.get(key)
                    figures[(number, name, page)] = {
                        'number':number, 'name':name, 'page':page, 'side':side, 'source':source,
                        'group':item['group'], 'saved':previous,
                        'box':previous.get('editor_box') if previous and previous.get('editor_box') else
                            [args.get(k) for k in ('x','y','width','height')]}
    return run, figures


def review_image(run, row):
    from pathlib import Path
    path = Path(row['source']['body_png']).resolve()
    if run.resolve() not in path.parents or not path.is_file():
        raise FileNotFoundError('Source image is unavailable.')
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != row['source']['body_sha256']:
        raise ValueError('Source image changed since import.')
    return data


def edit_crop(job_id, number, name, page, bounds, angle, save, confirm_edges=False):
    with service._lock:
        run, figures = review_figures(job_id)
        row = figures.get((number, name, page))
        if not row:
            raise FileNotFoundError('Crop review figure not found.')
        left, top, right, bottom = bounds
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1 and -180 <= angle <= 180):
            raise ValueError('Set valid crop edges and rotation.')
        with Image.open(BytesIO(review_image(run, row))) as image:
            w, h = image.size
            box = [math.floor(left*w), math.floor(top*h), math.ceil(right*w), math.ceil(bottom*h)]
            entry = {'group':row['group'], 'filename':name, 'source_body_sha256':row['source']['body_sha256'],
                     'source_pixel_box':box, 'rotation':angle,
                     'editor_box':[left*1000, top*1000, (right-left)*1000, (bottom-top)*1000],
                     'reason':'Manually reviewed in EJEE Import.'}
            output, report = render_reviewed_crop(image, entry)
        if save:
            if report['edge_warnings'] and not confirm_edges:
                raise ValueError('Image ink reaches the crop edge. Allow clearance on ' + ', '.join(report['edge_warnings']) + '.')
            if report['edge_warnings']:
                entry['confirmed_edge_warnings'] = report['edge_warnings']
            path = run / 'manual_crop_reviews.json'
            records = service.read_json(path, [])
            key = lambda item: (item['group'], item['filename'], item['source_body_sha256'])
            service.write_json(path, [item for item in records if key(item) != key(entry)] + [entry])
        buffer = BytesIO()
        output.save(buffer, format='PNG')
        return buffer.getvalue(), report['edge_warnings']
