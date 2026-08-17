import unittest
from unittest.mock import call, patch

from dorm_request import fetch_beds, is_success_response, parse_bed_payload, should_list_beds


class SuccessResponseTests(unittest.TestCase):
    def test_result_code_zero_is_success(self):
        self.assertTrue(
            is_success_response(200, '{"errorMsg":"","result":null,"resultCode":0}', None)
        )

    def test_http_200_business_failure_is_not_success(self):
        self.assertFalse(
            is_success_response(
                200,
                '{"errorMsg":"选宿还未开始","result":null,"resultCode":1}',
                None,
            )
        )

    def test_non_json_response_is_not_success(self):
        self.assertFalse(is_success_response(200, "temporary gateway response", None))

    def test_success_text_is_an_additional_requirement(self):
        body = '{"errorMsg":"","result":null,"resultCode":0}'
        self.assertFalse(is_success_response(200, body, "已选中"))
        self.assertTrue(is_success_response(200, body, '"resultCode":0'))


class BedPayloadTests(unittest.TestCase):
    def test_extracts_bed_records_and_total(self):
        payload = {
            "errorMsg": "",
            "result": {
                "data": [
                    {
                        "bed": "1",
                        "building": "梅1",
                        "campus": "梅园",
                        "dormitory": "413",
                        "sid": "c493c8fe-fdae-4ff8-b6e7-addc9146af15",
                        "status": True,
                    }
                ],
                "total": 62,
            },
            "resultCode": 0,
        }

        beds, total = parse_bed_payload(payload)

        self.assertEqual(total, 62)
        self.assertEqual(beds[0]["sid"], "c493c8fe-fdae-4ff8-b6e7-addc9146af15")
        self.assertTrue(beds[0]["status"])

    def test_rejects_business_failure(self):
        with self.assertRaisesRegex(ValueError, "选宿还未开始"):
            parse_bed_payload({"errorMsg": "选宿还未开始", "result": None, "resultCode": 1})

    @patch("dorm_request.fetch_bed_page")
    def test_fetches_all_pages(self, fetch_bed_page):
        fetch_bed_page.side_effect = [
            ([{"sid": "first"}], 2),
            ([{"sid": "second"}], 2),
        ]

        beds, total = fetch_beds(
            "https://example.test/dorms.rst",
            {"session": "value"},
            15.0,
            "梅园",
            "梅1",
            "413",
            "",
            "0",
        )

        self.assertEqual([bed["sid"] for bed in beds], ["first", "second"])
        self.assertEqual(total, 2)
        self.assertEqual(
            fetch_bed_page.call_args_list,
            [
                call(
                    "https://example.test/dorms.rst",
                    {"session": "value"},
                    15.0,
                    0,
                    "梅园",
                    "梅1",
                    "413",
                    "",
                    "0",
                ),
                call(
                    "https://example.test/dorms.rst",
                    {"session": "value"},
                    15.0,
                    1,
                    "梅园",
                    "梅1",
                    "413",
                    "",
                    "0",
                ),
            ],
        )


class InteractiveModeTests(unittest.TestCase):
    def test_bed_lookup_is_the_default_answer(self):
        self.assertTrue(should_list_beds(""))
        self.assertTrue(should_list_beds("Y"))
        self.assertTrue(should_list_beds("是"))

    def test_explicit_negative_answer_skips_bed_lookup(self):
        self.assertFalse(should_list_beds("n"))
        self.assertFalse(should_list_beds("NO"))
        self.assertFalse(should_list_beds("否"))


if __name__ == "__main__":
    unittest.main()
