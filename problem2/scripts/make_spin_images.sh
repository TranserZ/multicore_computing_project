#!/usr/bin/env bash
# SW 비교용 디스크 이미지 두 개를 만든다 (tools/resources/).
#   parsec_spin1680k.img : parsec_barrier의 SPIN_COUNTER_MAX 35000 -> 1,680,000 (spin 한도를 늘린 SW 방법)
#   parsec_spin0.img     : 한도 0 (spin 없이 바로 잠듦)
# streamcluster 바이너리의 두 spin 루프 비교 상수(cmp $0x88b7 = 34999, 파일 오프셋 0xb742, 0xb7dc)를
# 이미지 안에서 직접 고친다. 다른 이미지에서는 assert에서 멈춘다.
#   (파티션 시작 1048576 B, 바이너리 첫 블록 4316789, 블록 4096 B: debugfs로 확인한 값)
set -euo pipefail
cd "$(dirname "$0")/../../tools/resources"
for v in spin1680k spin0; do
  [[ -f parsec_$v.img ]] || cp --sparse=always parsec.img parsec_$v.img
done
python3 - <<'EOF'
import struct
PART = 1048576; BLK0 = 4316789; BS = 4096
offs = [0xb742, 0xb7dc]   # imm32 of the two `cmp $0x88b7` in streamcluster
def patch(img, val):
    with open(img, 'r+b') as f:
        for fo in offs:
            pos = PART + (BLK0 + fo // BS) * BS + fo % BS
            f.seek(pos); old = f.read(4)
            if old == struct.pack('<I', val):
                continue                     # already patched
            assert old == bytes.fromhex('b7880000'), (img, hex(fo), old.hex())
            f.seek(pos); f.write(struct.pack('<I', val))
    print(img, '->', val)
patch('parsec_spin1680k.img', 1679999)   # i < 1,680,000
patch('parsec_spin0.img', 0)             # exits after one iteration
EOF
