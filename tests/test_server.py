import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import server


class FakeRequest:
    def __init__(self, content=b""):
        self.content = content

    async def stream(self):
        for offset in range(0, len(self.content), 5):
            yield self.content[offset:offset + 5]


class SequenceSearchTests(unittest.TestCase):
    def run_search(self, genome, sequence, reverse=False, fuzzy=False, mismatches=0, chunk_size=4):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        genome_path = root / "genome.sequence"
        index_path = root / "matches.index"
        genome_path.write_bytes(genome)
        with patch.object(server, "CHUNK_SIZE", chunk_size):
            genome_length, match_count = server._scan_genome(
                genome_path, index_path, sequence, reverse, fuzzy, mismatches
            )
        state = {
            "result": {
                "genome_path": genome_path,
                "index_path": index_path,
                "genome_length": genome_length,
                "total_matches": match_count,
                "sequence": sequence,
                "fuzzy": fuzzy,
            }
        }
        return server._read_match_page(state, 1, 100)

    def test_normalizes_fasta_headers_and_wrapped_lines_across_chunks(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source.fa"
            genome = Path(directory) / "genome.sequence"
            source.write_bytes(b">header that spans chunks\nac tg\r\n>second\nnnACG")
            with patch.object(server, "CHUNK_SIZE", 5):
                length = server._normalize_file(source, genome)
            self.assertEqual(length, 9)
            self.assertEqual(genome.read_bytes(), b"ACTGNNACG")

    def test_finds_overlapping_matches_across_chunk_boundary(self):
        matches = self.run_search(b"TTACGTT", "ACG", chunk_size=4)
        self.assertEqual([(match["start"], match["end"]) for match in matches], [(3, 5)])

        overlapping = self.run_search(b"AAAAA", "AAA", chunk_size=2)
        self.assertEqual([match["start"] for match in overlapping], [1, 2, 3])

    def test_reverse_complement_and_fuzzy_mismatch_counts(self):
        matches = self.run_search(
            b"GCTTAAGT", "AAGC", reverse=True, fuzzy=True, mismatches=1, chunk_size=3
        )
        self.assertEqual(
            [(match["start"], match["strand"], match["mismatches"]) for match in matches],
            [(1, "-", 0), (5, "+", 1)],
        )

    def test_chunked_upload_search_pagination_and_csv_export(self):
        content = b">chr1\nTTACGTT\n>chr2\nGCTT"
        async def exercise_routes():
            upload = await server.create_upload(
                server.UploadRequest(filename="sample.fa", size=len(content))
            )
            upload_id = upload["upload_id"]
            try:
                for offset in range(0, len(content), 5):
                    await server.upload_chunk(
                        upload_id,
                        FakeRequest(content[offset:offset + 5]),
                        offset,
                    )

                result = await server.search_upload(
                    upload_id,
                    server.SearchRequest(sequence="ACG", reverse_complement=True),
                )
                self.assertEqual(result["genome_length"], 11)
                self.assertEqual(result["total_matches"], 2)
                self.assertEqual(
                    [(match["start"], match["strand"]) for match in result["matches"]],
                    [(3, "+"), (4, "-")],
                )

                page = await server.get_matches(upload_id, page=2, page_size=1)
                self.assertEqual(page["matches"][0]["strand"], "-")
                export = await server.export_matches(upload_id)
                csv_content = "".join([part async for part in export.body_iterator])
                self.assertIn("start_bp", csv_content)
                self.assertIn("sample.fa,ACG,3,+,3,5", csv_content)
            finally:
                await server.cleanup_uploads()

        asyncio.run(exercise_routes())


if __name__ == "__main__":
    unittest.main()
