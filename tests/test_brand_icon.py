import io
import unittest
from unittest.mock import Mock

from installer_runtime import server


class BrandIconTests(unittest.TestCase):
    def test_brand_icon_route_serves_the_tracked_macos_asset(self):
        asset = (server.ROOT / 'installer_materials/projects/manivault-studio/macos/main-folder-icon.png')
        self.assertTrue(asset.is_file())

        handler = object.__new__(server.Handler)
        handler.path = '/brand-icon.png?v=1'
        handler.wfile = io.BytesIO()
        handler.send_response = Mock()
        handler.send_header = Mock()
        handler.end_headers = Mock()

        handler.handle_get()

        handler.send_response.assert_called_once_with(200)
        headers = {call.args[0]: call.args[1] for call in handler.send_header.call_args_list}
        self.assertEqual(headers['Content-Type'], 'image/png')
        self.assertEqual(headers['Cache-Control'], 'no-cache')
        self.assertEqual(handler.wfile.getvalue(), asset.read_bytes())
        self.assertTrue(handler.wfile.getvalue().startswith(b'\x89PNG\r\n\x1a\n'))


if __name__ == '__main__':
    unittest.main()
