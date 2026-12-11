"""Import an audited, public-only additions file, keeping all existing Shipflix rows."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.upstream import import_additions

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('input', type=Path)
    parser.add_argument('--date', required=True)
    args = parser.parse_args()
    receipt = import_additions(Path(__file__).resolve().parents[1], json.loads(args.input.read_text()), args.date)
    print(json.dumps({'added': len(receipt['addedFolderKeys']),
                      'preserved': receipt['preservedExistingFolders']}))
