"""Export byte-for-byte iCourse screenshots from the December 21 review."""
import contextlib
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import time
import zipfile

from PIL import Image

from main import ICourseClient, login_with_retry
from semester import status
from src.api.icourse import fetch_ppt_image

COURSE = '37757'
LECTURE = '734397'

def export():
    client = ICourseClient(login_with_retry(max_attempts=6))
    course = client.get_course_detail(COURSE)
    meeting = next(row for row in course['lectures'] if str(row['sub_id']) == LECTURE)
    assert course['title'] == '数据结构' and meeting['date'] == '2026-12-21' and meeting['has_playback']
    slides = client.get_ppt_list(COURSE, LECTURE)
    status('Screenshots listed', len(slides))

    def load(pair):
        index, slide = pair
        for attempt in range(3):
            data = fetch_ppt_image(client, slide, max_attempts=1, timeout=18)
            if data:
                try:
                    with Image.open(io.BytesIO(data)) as image:
                        image_format = image.format
                        image.verify()
                    extension = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}.get(image_format)
                    if extension:
                        return index, slide, extension, data
                except Exception:
                    pass
            time.sleep(attempt + 1)
        return index, slide, None, None

    Path('sealed').mkdir(exist_ok=True)
    rows = []
    with ThreadPoolExecutor(max_workers=5) as pool, zipfile.ZipFile('raw-screens.zip', 'w') as archive:
        for index, slide, extension, data in pool.map(load, enumerate(slides, 1)):
            timecode = slide['created_sec']
            row = {'index': index, 'second': timecode, 'id': slide['id']}
            if data:
                filename = f'{index:03d}-{timecode:05d}.{extension}'
                archive.writestr(filename, data)
                row.update(file=filename, sha256=hashlib.sha256(data).hexdigest())
            rows.append(row)
        archive.writestr('manifest.json', json.dumps({
            'course': COURSE, 'sub_id': LECTURE, 'date': meeting['date'], 'frames': rows,
        }, ensure_ascii=False))
    status('Screenshots retrieved', sum('file' in row for row in rows), 'of', len(rows))
    subprocess.run([
        'openssl', 'cms', '-encrypt', '-binary', '-stream', '-aes-256-cbc',
        '-in', 'raw-screens.zip', '-outform', 'DER', '-out', 'sealed/screens.der',
        'scripts/semester-recipient.pem',
    ], check=True)

if __name__ == '__main__':
    with open(os.devnull, 'w') as sink, contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        try:
            export()
        except Exception as error:
            status('Stopped', type(error).__name__)
            raise SystemExit(1) from None
