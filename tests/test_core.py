import unittest
from aurora.core import validate_profile, choose_model, validate_choice

class SafetyTests(unittest.TestCase):
    def test_rejects_openvpn_execution_hooks(self):
        with self.assertRaises(ValueError):
            validate_profile('client\nremote example.org 1194\nup evil.exe', '.ovpn')
    def test_rejects_wireguard_hooks(self):
        with self.assertRaises(ValueError):
            validate_profile('[Interface]\nPrivateKey = secret\nPostUp = evil\n[Peer]\nEndpoint = example.org:51820', '.conf')
    def test_accepts_inline_openvpn(self):
        self.assertEqual(validate_profile('client\nremote example.org 1194\n<ca>\ncertificate\n</ca>', '.ovpn')[0], 'openvpn')
    def test_rejects_ai_unknown_id(self):
        with self.assertRaises(ValueError): validate_choice({'profile_id':'evil'}, ['safe'])
    def test_rejects_ai_extra_fields(self):
        with self.assertRaises(ValueError): validate_choice({'profile_id':'safe','command':'evil'}, ['safe'])
    def test_prefers_light_local_model(self):
        models = [{'name':'large:70b','size':40000000000}, {'name':'qwen3:4b','size':2500000000}, {'name':'small:1b','size':800000000}]
        self.assertEqual(choose_model(models), 'qwen3:4b')
    def test_cloud_model_not_selected(self):
        with self.assertRaises(ValueError): choose_model([{'name':'model:cloud','size':0}])

if __name__ == '__main__': unittest.main()
