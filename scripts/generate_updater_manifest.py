import argparse, json, hashlib, os, glob, sys
from pathlib import Path

# Generates a simple Tauri updater manifest from NSIS updater artifacts.
# Expected files in assets dir: *.nsis.zip and *.nsis.zip.sig

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--assets-dir', required=True)
    ap.add_argument('--version', required=True)
    ap.add_argument('--notes', default='')
    ap.add_argument('--channel', default='stable', choices=['stable','beta'])
    ap.add_argument('--repo', default='veroteknic/jarvis-mvp')
    ap.add_argument('--tag', required=True)
    args = ap.parse_args()
    assets = Path(args.assets_dir)
    zips = sorted(assets.glob('*nsis.zip'))
    if not zips:
        print('No nsis.zip found', file=sys.stderr)
        sys.exit(1)
    zip_path = zips[0]
    sig_path = Path(str(zip_path) + '.sig')
    if not sig_path.exists():
        print(f'Missing signature: {sig_path}', file=sys.stderr)
        sys.exit(1)
    signature = sig_path.read_text(encoding='utf-8').strip()
    url = f"https://github.com/{args.repo}/releases/download/{args.tag}/{zip_path.name}"
    manifest = {
        'version': args.version,
        'notes': args.notes,
        'pub_date': __import__('datetime').datetime.utcnow().replace(microsecond=0).isoformat() + 'Z',
        'platforms': {
            'windows-x86_64': {
                'signature': signature,
                'url': url
            }
        }
    }
    out = assets / ('latest-beta.json' if args.channel == 'beta' else 'latest.json')
    out.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(out)

if __name__ == '__main__':
    main()
