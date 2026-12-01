import json
import unittest

from container_contents import (
    canonical_port, content_display, decode_contents, encode_contents, validate_content_rows, effective_contents, legacy_content_rows,
)


class ContainerContentsTests(unittest.TestCase):
    def item(self, **changes):
        return dict(client_number="0012", article="Example plant", size="30-40 cm",
                    quantity=120, unit="Pots", cases=2, plants_per_pot=5, **changes)

    def test_round_trip_preserves_clients_units_and_optional_values(self):
        first = self.item()
        second = dict(first, client_number="0034", quantity=None, cases=None, plants_per_pot=None)
        self.assertEqual(decode_contents(encode_contents([first, second])), [first, second])

    def test_blank_placeholder_is_not_an_order(self):
        self.assertEqual(validate_content_rows([{"unit": "Pieces"}]), [])
        self.assertEqual(validate_content_rows([]), [])

    def test_partial_item_is_rejected(self):
        for item in ({"article": "Example"}, {"client_number": "12"}):
            with self.assertRaises(ValueError):
                validate_content_rows([item])

    def test_client_number_is_text_and_digits_only(self):
        self.assertEqual(decode_contents(encode_contents([self.item()]))[0]["client_number"], "0012")
        for client in ("CLIENT 12", "12.0", "", "-12"):
            with self.assertRaises(ValueError):
                validate_content_rows([dict(self.item(), client_number=client)])

    def test_bad_amounts_cannot_be_saved(self):
        for field in ("quantity", "cases", "plants_per_pot"):
            for value in (0, -1, 1.2, float("nan"), float("inf"), "not a number", True):
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    validate_content_rows([dict(self.item(), **{field: value})])

    def test_invalid_saved_data_is_not_silently_discarded(self):
        for value in ('{"bad":true}', '[{"article":"incomplete"}]', 'bad JSON'):
            with self.assertRaises(ValueError):
                decode_contents(value)

    def test_contents_display_includes_all_clients_and_amounts(self):
        items = [self.item(), dict(self.item(), client_number="34", quantity=250, unit="Pieces")]
        clients, summary = content_display({"contents_json": encode_contents(items), "notes": "Keep upright"})
        self.assertEqual(clients, "0012, 34")
        self.assertIn("120 pots", summary)
        self.assertIn("250 pieces", summary)
        self.assertIn("5 plants/pot", summary)
        self.assertNotIn("Keep upright", summary)

    def test_legacy_notes_are_preserved(self):
        note = "Client No.: 0012\nExample plant\nCLIENT 34 : another plant"
        row = {"notes": note}
        self.assertEqual(content_display(row), ("0012, 34", ""))
        self.assertEqual(row, {"notes": note})

    def test_legacy_actual_format(self):
        note = "CLIENT 7073 SANSEVIERIA LAURENTII / 60-70CM / 2600PCS /2 WOODEN CSE\nCLIENT 7047 SANSEVIERIA SUPERBA / 32-42CM / 6000PCS /4 WOODEN CSE"
        row = {"notes": note}
        result = effective_contents(row)
        self.assertEqual([x["client_number"] for x in result], ["7073", "7047"])
        self.assertEqual([x["quantity"] for x in result], [2600, 6000])
        self.assertEqual([x["cases"] for x in result], [2, 4])
        self.assertEqual(row["notes"], note)

    def test_legacy_pots_and_unknown_client(self):
        note = "Client NO. 7050\nSANSEVIERIA LAURENTII H30-40CM 5pp/ 15200pots/ 8 wooden cases"
        result = legacy_content_rows(note)[0]
        self.assertEqual((result["quantity"], result["unit"], result["plants_per_pot"]), (15200, "Pots", 5))
        self.assertEqual(legacy_content_rows("Zeylanica H40-50cm 5 wooden cases"), [])

    def test_existing_port_spellings_have_consistent_labels(self):
        for raw in ("RTM", "Rotterdam port", "ROTTERDAM PORT "):
            self.assertEqual(canonical_port(raw, "destination_port"), "Rotterdam")
        for raw in ("xiamen port", "Xiamen", " XIAMEN "):
            self.assertEqual(canonical_port(raw, "origin_port"), "Xiamen")
        self.assertEqual(canonical_port("Other port", "origin_port"), "Other port")


if __name__ == "__main__":
    unittest.main()
