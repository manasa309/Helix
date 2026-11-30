import asyncio
import csv
import heapq
import io
import logging
import math
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool


ROOT_DIR = Path(__file__).parent
CHUNK_SIZE = 1024 * 1024
CONTEXT_SIZE = 15
MAX_MISMATCHES = 5
MAX_QUERY_LENGTH = 1_000_000
MATCH_RECORD = 9
IUPAC_BASES = frozenset("ACGTNRYSWKMBDHV")
VALID_SOURCE_BYTES = set(b"ACGTNRYSWKMBDHV")
SOURCE_DELETE = bytes(
    value for value in range(256) if value not in VALID_SOURCE_BYTES
)
COMPLEMENT = str.maketrans(
    "ACGTNRYSWKMBDHV", "TGCANYRSWMKVHDB"
)

logger = logging.getLogger("dna_sequence_identifier")
logging.basicConfig(level=logging.INFO)

app = FastAPI(title="DNA Sequence Identifier")
uploads: Dict[str, dict] = {}


class SearchRequest(BaseModel):
    sequence: str
    reverse_complement: bool = False
    fuzzy: bool = False
    mismatches: int = Field(default=1, ge=0, le=MAX_MISMATCHES)


class UploadRequest(BaseModel):
    filename: str
    size: int = Field(gt=0)


def _normalize_file(source_path: Path, genome_path: Path) -> int:
    """Write a whitespace-free, header-free IUPAC sequence in bounded memory."""
    genome_length = 0
    at_line_start = True
    in_header = False

    with source_path.open("rb") as source, genome_path.open("wb") as genome:
        while True:
            raw = source.read(CHUNK_SIZE)
            if not raw:
                break

            for line_part in raw.splitlines(keepends=True):
                if at_line_start and line_part.startswith(b">"):
                    in_header = True

                if not in_header:
                    bases = line_part.upper().translate(None, SOURCE_DELETE)
                    if bases:
                        genome.write(bases)
                        genome_length += len(bases)

                ended_line = line_part.endswith((b"\r", b"\n"))
                if ended_line:
                    at_line_start = True
                    in_header = False
                else:
                    at_line_start = False

    return genome_length


def _find_seed_candidates(
    sequence: bytes, patterns: List[Tuple[bytes, str]], mismatches: int,
    first_new_start: int,
) -> Iterable[Tuple[int, str]]:
    pattern_length = len(patterns[0][0])
    window_count = max(0, len(sequence) - pattern_length + 1)

    for pattern, strand in patterns:
        if mismatches == 0:
            cursor = first_new_start
            while cursor <= len(sequence) - pattern_length:
                found = sequence.find(pattern, cursor)
                if found < 0:
                    break
                yield found, strand
                cursor = found + 1
            continue

        candidates = bytearray(window_count)
        segment_count = mismatches + 1
        base_width, remainder = divmod(pattern_length, segment_count)
        segment_start = 0
        for segment_index in range(segment_count):
            segment_width = base_width + (1 if segment_index < remainder else 0)
            seed = pattern[segment_start:segment_start + segment_width]
            cursor = 0
            while cursor <= len(sequence) - segment_width:
                found = sequence.find(seed, cursor)
                if found < 0:
                    break
                candidate_start = found - segment_start
                if first_new_start <= candidate_start < window_count:
                    candidates[candidate_start] = 1
                cursor = found + 1
            segment_start += segment_width

        for candidate_start in range(first_new_start, window_count):
            if candidates[candidate_start]:
                observed = sequence[candidate_start:candidate_start + pattern_length]
                difference_count = 0
                for expected, actual in zip(pattern, observed):
                    if expected != actual:
                        difference_count += 1
                        if difference_count > mismatches:
                            break
                if difference_count <= mismatches:
                    yield candidate_start, strand


def _scan_genome(
    genome_path: Path,
    index_path: Path,
    sequence: str,
    reverse_complement: bool,
    fuzzy: bool,
    mismatches: int,
) -> Tuple[int, int]:
    forward = sequence.encode("ascii")
    patterns = [(forward, "+")]
    reverse = sequence.translate(COMPLEMENT)[::-1].encode("ascii")
    if reverse_complement and reverse != forward:
        patterns.append((reverse, "-"))

    total_matches = 0
    genome_length = genome_path.stat().st_size
    carry = b""
    processed = 0
    with genome_path.open("rb") as genome, index_path.open("wb") as index:
        while True:
            block = genome.read(CHUNK_SIZE)
            if not block:
                break
            combined = carry + block
            first_new_start = 0
            candidate_streams = (
                _find_seed_candidates(
                    combined,
                    [pattern],
                    mismatches if fuzzy else 0,
                    first_new_start,
                )
                for pattern in patterns
            )
            hits = heapq.merge(*candidate_streams, key=lambda hit: (hit[0], hit[1]))
            for local_start, strand in hits:
                absolute_start = processed - len(carry) + local_start
                index.write(
                    absolute_start.to_bytes(8, "big")
                    + (b"\x00" if strand == "+" else b"\x01")
                )
                total_matches += 1

            processed += len(block)
            carry = combined[-(len(forward) - 1):] if len(forward) > 1 else b""

    return genome_length, total_matches


def _read_match_page(
    state: dict, page: int, page_size: int
) -> List[dict]:
    result = state["result"]
    start_index = (page - 1) * page_size
    end_index = min(start_index + page_size, result["total_matches"])
    matches = []
    with result["index_path"].open("rb") as index, result["genome_path"].open("rb") as genome:
        for match_number in range(start_index, end_index):
            index.seek(match_number * MATCH_RECORD)
            record = index.read(MATCH_RECORD)
            position = int.from_bytes(record[:8], "big")
            strand = "-" if record[8] else "+"
            snippet_start = max(0, position - CONTEXT_SIZE)
            snippet_end = min(
                result["genome_length"], position + len(result["sequence"]) + CONTEXT_SIZE
            )
            genome.seek(snippet_start)
            snippet = genome.read(snippet_end - snippet_start).decode("ascii")
            prefix_length = position - snippet_start
            matched_length = len(result["sequence"])
            expected = result["sequence"]
            if strand == "-":
                expected = expected.translate(COMPLEMENT)[::-1]
            matches.append({
                "number": match_number + 1,
                "strand": strand,
                "start": position + 1,
                "end": position + matched_length,
                "context_before": snippet[:prefix_length],
                "matched_sequence": snippet[prefix_length:prefix_length + matched_length],
                "context_after": snippet[prefix_length + matched_length:],
                "mismatches": (
                    sum(
                        left != right
                        for left, right in zip(
                            expected,
                            snippet[prefix_length:prefix_length + matched_length],
                        )
                    )
                    if result["fuzzy"] else 0
                ),
            })
    return matches


def _map_markers(state: dict, limit: int = 1500) -> Tuple[List[dict], bool]:
    result = state["result"]
    total = result["total_matches"]
    if total == 0:
        return [], False

    step = max(1, math.ceil(total / limit))
    markers = []
    with result["index_path"].open("rb") as index:
        for match_number in range(0, total, step):
            index.seek(match_number * MATCH_RECORD)
            record = index.read(MATCH_RECORD)
            markers.append({
                "position": int.from_bytes(record[:8], "big") + 1,
                "strand": "-" if record[8] else "+",
            })
    return markers, step > 1


def _translate(sequence: str) -> str:
    codons = {
        "TTT":"F","TTC":"F","TTA":"L","TTG":"L","TCT":"S","TCC":"S","TCA":"S","TCG":"S",
        "TAT":"Y","TAC":"Y","TAA":"*","TAG":"*","TGT":"C","TGC":"C","TGA":"*","TGG":"W",
        "CTT":"L","CTC":"L","CTA":"L","CTG":"L","CCT":"P","CCC":"P","CCA":"P","CCG":"P",
        "CAT":"H","CAC":"H","CAA":"Q","CAG":"Q","CGT":"R","CGC":"R","CGA":"R","CGG":"R",
        "ATT":"I","ATC":"I","ATA":"I","ATG":"M","ACT":"T","ACC":"T","ACA":"T","ACG":"T",
        "AAT":"N","AAC":"N","AAA":"K","AAG":"K","AGT":"S","AGC":"S","AGA":"R","AGG":"R",
        "GTT":"V","GTC":"V","GTA":"V","GTG":"V","GCT":"A","GCC":"A","GCA":"A","GCG":"A",
        "GAT":"D","GAC":"D","GAA":"E","GAG":"E","GGT":"G","GGC":"G","GGA":"G","GGG":"G",
    }
    return "".join(codons.get(sequence[offset:offset + 3], "X")
                   for offset in range(0, len(sequence) - 2, 3))


def _csv_rows(state: dict):
    result = state["result"]
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow([
        "match_number", "filename", "search_sequence", "search_length_bp",
        "strand", "start_bp", "end_bp", "mismatches", "execution_time_ms",
        "context_before", "matched_sequence", "context_after",
    ])
    yield output.getvalue()
    output.seek(0)
    output.truncate(0)

    total = result["total_matches"]
    with result["index_path"].open("rb") as index, result["genome_path"].open("rb") as genome:
        for match_number in range(total):
            index.seek(match_number * MATCH_RECORD)
            record = index.read(MATCH_RECORD)
            position = int.from_bytes(record[:8], "big")
            strand = "-" if record[8] else "+"
            snippet_start = max(0, position - CONTEXT_SIZE)
            snippet_end = min(
                result["genome_length"], position + len(result["sequence"]) + CONTEXT_SIZE
            )
            genome.seek(snippet_start)
            snippet = genome.read(snippet_end - snippet_start).decode("ascii")
            prefix_length = position - snippet_start
            matched = snippet[prefix_length:prefix_length + len(result["sequence"])]
            expected = result["sequence"]
            if strand == "-":
                expected = expected.translate(COMPLEMENT)[::-1]
            difference_count = (
                sum(a != b for a, b in zip(expected, matched))
                if result["fuzzy"] else 0
            )
            writer.writerow([
                match_number + 1, result["filename"], result["sequence"],
                len(result["sequence"]), strand, position + 1,
                position + len(result["sequence"]), difference_count,
                result["execution_time_ms"],
                snippet[:prefix_length], matched,
                snippet[prefix_length + len(result["sequence"]):],
            ])
            yield output.getvalue()
            output.seek(0)
            output.truncate(0)


def _validate_sequence(sequence: str) -> str:
    normalized = sequence.upper()
    if not normalized:
        raise HTTPException(status_code=400, detail="Enter a DNA sequence to search.")
    if len(normalized) > MAX_QUERY_LENGTH:
        raise HTTPException(status_code=400, detail="Search sequences may not exceed 1,000,000 bases.")
    invalid = sorted(set(normalized) - IUPAC_BASES)
    if invalid:
        raise HTTPException(
            status_code=400,
            detail="Use only IUPAC nucleotide characters: A, C, G, T, R, Y, S, W, K, M, B, D, H, V, N.",
        )
    return normalized


@app.get("/")
async def home():
    return FileResponse(ROOT_DIR / "index.html")


@app.get("/app.js")
async def javascript():
    return FileResponse(ROOT_DIR / "app.js", media_type="text/javascript")


@app.get("/app.css")
async def stylesheet():
    return FileResponse(ROOT_DIR / "app.css", media_type="text/css")


@app.get("/api/")
async def api_root():
    return {"message": "DNA Sequence Identifier API"}


@app.post("/api/uploads")
async def create_upload(upload: UploadRequest):
    filename = upload.filename
    size = upload.size
    allowed_extensions = {".txt", ".fasta", ".fa", ".fna"}
    if Path(filename).suffix.lower() not in allowed_extensions:
        raise HTTPException(status_code=400, detail="Upload a .txt, .fasta, .fa, or .fna file.")

    upload_id = str(uuid.uuid4())
    directory = Path(tempfile.mkdtemp(prefix="dna-search-"))
    source_path = directory / "upload.data"
    source_path.touch()
    uploads[upload_id] = {
        "filename": Path(filename.replace("\\", "/")).name,
        "size": size,
        "received": 0,
        "directory": directory,
        "source_path": source_path,
        "lock": asyncio.Lock(),
        "searching": False,
        "result": None,
    }
    return {"upload_id": upload_id, "chunk_size": CHUNK_SIZE}


@app.put("/api/uploads/{upload_id}/chunk")
async def upload_chunk(upload_id: str, request: Request, offset: int = Query(ge=0)):
    state = uploads.get(upload_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Upload session not found.")

    async with state["lock"]:
        if state["searching"] or state["result"] is not None:
            raise HTTPException(status_code=409, detail="This upload can no longer be changed.")
        if offset != state["received"]:
            raise HTTPException(status_code=409, detail=f"Expected upload offset {state['received']}.")

        written = 0
        too_large = False
        with state["source_path"].open("ab") as destination:
            async for data in request.stream():
                written += len(data)
                if state["received"] + written > state["size"]:
                    too_large = True
                    break
                destination.write(data)
        if too_large:
            with state["source_path"].open("r+b") as destination:
                destination.truncate(state["received"])
            raise HTTPException(status_code=400, detail="Uploaded data exceeds the declared file size.")
        if written == 0:
            raise HTTPException(status_code=400, detail="The upload chunk was empty.")
        state["received"] += written
        return {"received": state["received"], "size": state["size"]}


@app.post("/api/uploads/{upload_id}/search")
async def search_upload(upload_id: str, search: SearchRequest):
    state = uploads.get(upload_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Upload session not found.")

    sequence = _validate_sequence(search.sequence)
    if search.fuzzy and search.mismatches >= len(sequence):
        raise HTTPException(
            status_code=400,
            detail="Mismatch allowance must be smaller than the search sequence length.",
        )
    async with state["lock"]:
        if state["searching"]:
            raise HTTPException(status_code=409, detail="A search is already running for this upload.")
        if state["result"] is not None:
            raise HTTPException(status_code=409, detail="This upload has already been searched.")
        if state["received"] != state["size"]:
            raise HTTPException(status_code=409, detail="The file upload is incomplete.")
        state["searching"] = True

    genome_path = state["directory"] / "genome.sequence"
    index_path = state["directory"] / "matches.index"

    def perform_search():
        started = time.perf_counter()
        try:
            genome_length = _normalize_file(state["source_path"], genome_path)
            total_matches = _scan_genome(
                genome_path,
                index_path,
                sequence,
                search.reverse_complement,
                search.fuzzy,
                search.mismatches,
            )
            state["source_path"].unlink(missing_ok=True)
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            gc_count = sequence.count("G") + sequence.count("C")
            result = {
                "filename": state["filename"],
                "sequence": sequence,
                "sequence_length": len(sequence),
                "gc_content": round(gc_count / len(sequence) * 100, 2),
                "translation": _translate(sequence),
                "genome_length": genome_length,
                "total_matches": total_matches[1],
                "execution_time_ms": elapsed_ms,
                "fuzzy": search.fuzzy,
                "mismatches_allowed": search.mismatches if search.fuzzy else 0,
                "reverse_complement": search.reverse_complement,
                "genome_path": genome_path,
                "index_path": index_path,
            }
            state["result"] = result
            markers, map_sampled = _map_markers(state)
            response = {
                key: value for key, value in result.items()
                if key not in {"genome_path", "index_path"}
            }
            response.update({
                "map_markers": markers,
                "map_sampled": map_sampled,
                "page": 1,
                "page_size": 25,
                "matches": _read_match_page(state, 1, 25),
            })
            return response
        finally:
            state["searching"] = False

    try:
        return await run_in_threadpool(perform_search)
    except Exception as error:
        logger.exception("DNA search failed for upload %s", upload_id)
        raise HTTPException(status_code=500, detail=f"Could not process this DNA file: {error}") from error


@app.get("/api/uploads/{upload_id}/matches")
async def get_matches(
    upload_id: str,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=100),
):
    state = uploads.get(upload_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Search session not found.")
    if state["result"] is None:
        raise HTTPException(status_code=409, detail="Search results are not ready.")
    result = state["result"]
    total_pages = max(1, math.ceil(result["total_matches"] / page_size))
    if page > total_pages:
        raise HTTPException(status_code=400, detail=f"Page must be between 1 and {total_pages}.")
    return {
        "page": page,
        "page_size": page_size,
        "total_pages": total_pages,
        "total_matches": result["total_matches"],
        "matches": _read_match_page(state, page, page_size),
    }


@app.get("/api/uploads/{upload_id}/export")
async def export_matches(upload_id: str):
    state = uploads.get(upload_id)
    if state is None:
        raise HTTPException(status_code=404, detail="Search session not found.")
    if state["result"] is None:
        raise HTTPException(status_code=409, detail="Search results are not ready.")
    return StreamingResponse(
        _csv_rows(state),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="dna_matches.csv"'},
    )


@app.on_event("shutdown")
async def cleanup_uploads():
    for state in uploads.values():
        shutil.rmtree(state["directory"], ignore_errors=True)
    uploads.clear()
