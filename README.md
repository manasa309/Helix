# Helix DNA Sequence Search

A dark, browser-based dashboard for searching large `.txt`, `.fasta`, `.fa`, and `.fna` files. Files are uploaded in chunks; the server normalizes and scans sequences in bounded memory, then stores match locations in temporary files for pagination and CSV export.

## Run locally

```powershell
python -m pip install -r requirements.txt
python -m uvicorn server:app --reload
```

Open <http://127.0.0.1:8000>. Uploaded files and search indexes are stored in the system temporary directory and removed when the server shuts down.

## Search behavior

- FASTA headers, whitespace, and line breaks are ignored; bases are normalized to uppercase.
- Queries accept IUPAC nucleotide symbols and are matched literally (ambiguity symbols are not expanded as wildcards).
- Reverse-complement search reports `+` and `-` strand hits. Optional fuzzy search allows up to five substitutions (no insertions or deletions).
- Coordinates are one-based and inclusive. The map samples markers for display when there are more than 1,500 hits; counts, pagination, and CSV export include every hit.
- GC content and translation are calculated from the entered target sequence.
