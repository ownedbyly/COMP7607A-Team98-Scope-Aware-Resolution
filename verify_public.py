"""Verify the public edition offline with Python 3.10+."""
import csv
import hashlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
DEV = ROOT / 'R4_2_DEV_EVIDENCE.zip'
HELD = ROOT / 'evidence/Heldout/heldout_20261215T131529Z_b28d5b9c_UPLOAD.zip'


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def main():
    for file in ['SHA256SUMS.txt', 'R4_3_PACKAGE.sha256', 'PATCH_SHA256SUMS.txt']:
        rows = (ROOT / file).read_text(encoding='utf-8').splitlines()
        for line in rows:
            path = ROOT / line[66:]
            require(digest(path.read_bytes()) == line[:64], f'Changed file: {path}')
        print(file, len(rows), 'entries verified')
    sys.path.insert(0, str(ROOT / 'CURRENT_PROJECT_R4_3'))
    import r4
    require(r4.candidate() == r4.read(r4.LOCK), 'Frozen protocol drift')
    require(r4.sha(r4.LOCK) == '2c184af36d8bf0e3b2f92f953acb5bc852d6a205a3f996e2bf9a4e74e8ac42da', 'Unexpected lock')
    require(digest(DEV.read_bytes()) == 'aec5c2cb219ae1b927c52fc1bd7b7d6aa78dda7ac18c7860614237aa3aa1bc9e',
            'Public development archive drift')
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(DEV) as z:
        z.extractall(folder)
        root = Path(folder) / 'Team98_R4_2'
        for line in (root/'PACKAGE.sha256').read_text(encoding='utf-8').splitlines():
            require(digest((root/line[66:]).read_bytes()) == line[:64], line[66:])
        proc = subprocess.run([sys.executable, '-B', '-X', 'utf8', str(ROOT/'tools/verify_public_dev.py'),
                               '--package-root', str(root)], cwd=folder, check=True,
                              stdout=subprocess.PIPE, encoding='utf-8')
        result = json.loads(proc.stdout.splitlines()[-1])
        require(result['raw_outputs_sha256'] == r4.read(r4.LOCK)['development_evidence']['raw_outputs_sha256'],
                'Drift in raw development evidence')
        require(result['action_compliant'] == result['decisions'] == 48, 'Development mismatch')
        print('Development: 48/48, 195 logical calls independently replayed.')
    require(digest(HELD.read_bytes()) == '1fa2ccccc222246fd36df3aaeb2733657c77b750c1c49ebce4679c5de4f87e5c',
            'Held-out archive drift')
    with zipfile.ZipFile(HELD) as z:
        def rows(name):
            return list(csv.DictReader(io.StringIO(z.read('run/'+name).decode('utf-8'))))
        scores = rows('metrics.csv')
        require(len(scores) == 144, 'Missing score rows')
        calls = rows('call_usage.csv')
        require(len(calls) == 588 and sum(int(r['summed_tokens']) for r in calls)==745458, 'Token mismatch')
        complete = [r for r in scores if r['status']=='completed']
        require(len(complete)==142, 'Coverage mismatch')
        joint = set.intersection(*[{r['episode_id'] for r in complete if r['condition']==c}
                                   for c in ('C1','C2','C3','C4')])
        require(len(joint)==35, 'Paired coverage mismatch')
        for c, correct, common in zip(('C1','C2','C3','C4'),(33,34,35,35),(32,33,35,35)):
            done = [r for r in complete if r['condition']==c]
            good = [r for r in done if r['action_compliant']=='1']
            require(len(good)==correct and sum(r['episode_id'] in joint for r in good)==common, c)
            print(f'{c}: {correct}/{len(done)}, common {common}/35')
        print('Held-out scores verified. 142/144 completed, 588 requests, 745458 tokens.')


if __name__ == '__main__':
    main()
