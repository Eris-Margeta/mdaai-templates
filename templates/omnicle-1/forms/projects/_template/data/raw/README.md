# Raw data (immutable)

Store originals exactly as received or recorded. Never edit, rename or delete a file here.
After adding files: `sha256sum <files> >> SHA256SUMS`. Check: `bash tools/guards/check-raw-immutable.sh projects/<id>/data/raw`.
A wrong file is not deleted: add a line to `CORRECTIONS.txt` saying which file is superseded by which.
