import unittest

from dorm_request import is_success_response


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


if __name__ == "__main__":
    unittest.main()
