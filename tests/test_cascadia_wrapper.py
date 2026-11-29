import importlib.util
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("cascadia_wrapper", ROOT / "src/cascadia_wrapper.py")
WRAPPER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(WRAPPER)


class Tokenizer:
    stop_token = "$"

    def __init__(self, tokens):
        self.reverse_index = [None] + tokens
        self.index = {token: i + 1 for i, token in enumerate(tokens)}
        self.stop_int = self.index[self.stop_token]

    def __len__(self):
        return len(self.index)

    def split(self, sequence):
        return sequence.split("|")


class CascadiaWrapperTests(unittest.TestCase):
    def test_removes_only_zero_mass_tokens_and_reindexes(self):
        tokenizer = Tokenizer(["$", "-[+0.000000]", "A", "M[Oxidation]", "[+0.000000]-"])
        self.assertIs(tokenizer, WRAPPER.align_tokenizer_vocabulary(tokenizer, 4))
        self.assertEqual([None, "$", "A", "M[Oxidation]"], tokenizer.reverse_index)
        self.assertEqual({"$": 1, "A": 2, "M[Oxidation]": 3}, tokenizer.index)
        self.assertEqual(1, tokenizer.stop_int)
        self.assertEqual(["A", "M[Oxidation]"], tokenizer.split(
            "[+0.000000]-|A|M[Oxidation]|-[+0.000000]"))

    def test_matching_checkpoint_keeps_zero_mass_tokens(self):
        tokenizer = Tokenizer(["$", "-[+0.000000]", "A", "[+0.000000]-"])
        original_index = tokenizer.index.copy()
        WRAPPER.align_tokenizer_vocabulary(tokenizer, 5)
        self.assertEqual(original_index, tokenizer.index)
        self.assertEqual(["-[+0.000000]", "A"], tokenizer.split("-[+0.000000]|A"))

    def test_unrelated_mismatch_fails_without_mutating_tokenizer(self):
        tokenizer = Tokenizer(["$", "A", "M[Oxidation]"])
        original_index = tokenizer.index.copy()
        with self.assertRaisesRegex(ValueError, "does not match checkpoint"):
            WRAPPER.align_tokenizer_vocabulary(tokenizer, 3)
        self.assertEqual(original_index, tokenizer.index)

    def test_patch_uses_checkpoint_size_and_preserves_factory_arguments(self):
        factory = unittest.mock.Mock(return_value=Tokenizer(["$", "-[+0.000000]", "A"]))
        peptide_tokenizer = types.SimpleNamespace(from_massivekb=factory)
        torch = types.SimpleNamespace(load=unittest.mock.Mock(return_value={
            "state_dict": {"decoder.aa_encoder.weight": types.SimpleNamespace(shape=(3, 512))}
        }))
        with patch.dict("sys.modules", {
            "torch": torch,
            "cascadia": types.ModuleType("cascadia"),
            "cascadia.depthcharge": types.ModuleType("cascadia.depthcharge"),
            "cascadia.depthcharge.tokenizers": types.SimpleNamespace(PeptideTokenizer=peptide_tokenizer),
        }):
            WRAPPER.patch_cascadia_tokenizer("model.ckpt")
            tokenizer = peptide_tokenizer.from_massivekb(reverse=False, replace_isoleucine_with_leucine=True)
        torch.load.assert_called_once_with("model.ckpt", map_location="cpu", weights_only=False)
        factory.assert_called_once_with(reverse=False, replace_isoleucine_with_leucine=True)
        self.assertEqual([None, "$", "A"], tokenizer.reverse_index)

    def test_dda_dispatch_does_not_invoke_cascadia_wrapper(self):
        spec = importlib.util.spec_from_file_location("dda_organism", ROOT / "src/OrganismID.py")
        organism = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(organism)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "PXD000001"
            source.mkdir()
            (source / "sample.mzML").touch()

            def sequence(command, **kwargs):
                Path(command[command.index("--output") + 1]).write_text("mztab")

            with patch.object(organism.subprocess, "run", side_effect=sequence) as run:
                outputs = organism.run_de_novo_sequencing(
                    str(source), str(root / "results"), use_cascadia=False)
            command = run.call_args.args[0]
            self.assertEqual(["casanovo", "sequence"], command[:2])
            self.assertFalse(any("cascadia" in part.lower() for part in command))
            self.assertEqual(1, len(outputs))


if __name__ == "__main__":
    unittest.main()
