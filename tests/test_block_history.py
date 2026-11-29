import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("block_organism", ROOT / "src/OrganismID.py")
ORGANISM = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ORGANISM)


class BlockHistoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.input = self.root / "sample_filtered70pct_slim.tsv"
        self.input.write_text("peptide\tscore\nABCDEFGHIJK\t0.9\n")
        self.data = self.root / "Peptonizer2000_data/sample_filtered70pct_slim"
        self.manifest = self.data / "peptonizer_iteration_manifest.json"
        self.calls = []

    def run_blocks(self, runner, **kwargs):
        with patch.object(ORGANISM, "run_peptonizer_attempt", side_effect=runner):
            return ORGANISM.generate_snakemake_commands(
                [str(self.input)], [(1, ["9606"]), (2, ["10090"]), (3, ["4932"])],
                ["562"], min_peptides=1, peptonizer_home=str(ROOT / "submodules/peptonizer2000"),
                **kwargs,
            )

    def result(self, data_dir, log_dir, score):
        Path(data_dir).mkdir(parents=True, exist_ok=True)
        Path(log_dir).mkdir(parents=True, exist_ok=True)
        (Path(log_dir) / "run.log").write_text("block log")
        result = Path(data_dir) / "peptonizer_result.csv"
        pd.DataFrame({
            "taxon_name": ["human", "bacteria"], "taxon_id": [9606, 562],
            "score": [score, 0.1],
        }).to_csv(result, index=False)
        return str(result)

    def test_retains_all_predictions_and_checkpoints_before_next_block(self):
        def runner(input_file, data_dir, log_dir, config_path, taxids, **kwargs):
            self.calls.append(taxids)
            manifest = json.loads(self.manifest.read_text())
            self.assertEqual("running", manifest["attempts"][-1]["status"])
            if len(self.calls) == 2:
                first = manifest["attempts"][0]
                self.assertEqual("completed", first["status"])
                self.assertTrue((self.data / first["result_file"]).is_file())
            return self.result(data_dir, log_dir, 0.8 if len(self.calls) == 1 else 0.9)

        outputs = self.run_blocks(runner)
        self.assertEqual(2, len(self.calls))
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual("completed", manifest["status"])
        self.assertEqual(3, manifest["total_blocks"])
        self.assertEqual(2, manifest["selected_block"])
        self.assertEqual(1, len(outputs))
        for attempt, score in zip(manifest["attempts"], [0.8, 0.9]):
            table = pd.read_csv(self.data / attempt["result_file"])
            self.assertEqual([9606, 562], table["taxon_id"].tolist())
            self.assertEqual(score, table.loc[0, "score"])
            self.assertTrue((self.data / attempt["log_dir"] / "run.log").exists())
        self.assertEqual(3, len(list(self.data.rglob("peptonizer_result.csv"))))
        self.assertEqual(0.9, pd.read_csv(outputs[0]).loc[0, "score"])

    def test_no_passing_block_still_retains_every_result(self):
        outputs = self.run_blocks(
            lambda infile, data, logs, *args, **kwargs: self.result(data, logs, 0.2))
        self.assertEqual([], outputs)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual(3, len(manifest["attempts"]))
        self.assertFalse(manifest["passed_threshold"])
        self.assertEqual("completed", manifest["status"])
        self.assertFalse((self.data / "peptonizer_result.csv").exists())
        self.assertTrue(all((self.data / a["result_file"]).exists() for a in manifest["attempts"]))
        self.assertEqual([], ORGANISM.selected_peptonizer_results(self.root))

    def test_error_retains_outputs_and_records_failed_attempt(self):
        def runner(infile, data, logs, *args, **kwargs):
            self.result(data, logs, 0.2)
            raise RuntimeError("test failure")

        with self.assertRaisesRegex(RuntimeError, "test failure"):
            self.run_blocks(runner)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual("failed", manifest["status"])
        self.assertEqual("failed", manifest["attempts"][0]["status"])
        self.assertIn("test failure", manifest["attempts"][0]["error"])
        self.assertTrue((self.data / "blocks/block_0001/data/peptonizer_result.csv").exists())

    def test_interruption_preserves_running_checkpoint_and_outputs(self):
        def runner(infile, data, logs, *args, **kwargs):
            self.result(data, logs, 0.2)
            raise KeyboardInterrupt()

        with self.assertRaises(KeyboardInterrupt):
            self.run_blocks(runner)
        manifest = json.loads(self.manifest.read_text())
        self.assertEqual("running", manifest["attempts"][0]["status"])
        self.assertTrue((self.data / "blocks/block_0001/data/peptonizer_result.csv").exists())

    def test_no_result_block_is_distinct_from_error(self):
        self.assertEqual([], self.run_blocks(lambda *args, **kwargs: None))
        manifest = json.loads(self.manifest.read_text())
        self.assertTrue(all(a["status"] == "no_result" for a in manifest["attempts"]))
        self.assertTrue(all(a["result_file"] is None for a in manifest["attempts"]))

    def test_broadcast_copies_selected_prediction_and_block_history(self):
        self.run_blocks(lambda infile, data, logs, *args, **kwargs: self.result(data, logs, 0.9))
        output = self.root / "organism"
        representative = output / "CasanovoSequence/PXD000001_first/Peptonizer2000_data/sample"
        import shutil
        shutil.copytree(self.data, representative)
        ORGANISM.broadcast_organism_results(
            str(output), "first.mzML", ["first.mzML", "second.mzML"],
            "PXD000001", 70,
        )
        destination = output / (
            "CasanovoSequence/PXD000001_second/Peptonizer2000_data/"
            "PXD000001_second_filtered70pct_slim")
        manifest = json.loads((destination / self.manifest.name).read_text())
        self.assertTrue((destination / manifest["attempts"][0]["result_file"]).exists())
        self.assertEqual(0.9, pd.read_csv(destination / "peptonizer_result.csv").loc[0, "score"])


if __name__ == "__main__":
    unittest.main()
