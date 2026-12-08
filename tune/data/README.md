# Stage A Texel dataset (v2.1)

Compressed with `zstd -19`. Each `*.epd.zst` decompresses to the EPD whose
SHA256 is recorded in `manifest.json` → `output_sha256`.

```sh
git fetch origin tune/texel-v1-data
git checkout origin/tune/texel-v1-data -- tune/data
zstd -d -f tune/data/*.zst
sha256sum -c <(python3 -c "import json;m=json.load(open('tune/data/manifest.json'));
print('\n'.join(f\"{h}  tune/data/{n}\" for n,h in m['output_sha256'].items()))")
```
