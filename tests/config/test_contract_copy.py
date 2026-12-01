import unittest

from tests.config.repository import CONTRACT_COPY, contract_directory

SOURCES = {
    "puertos.md": "puertos.md",
    "versiones.md": "versiones.md",
    "datos.md": "datos.md",
    "identidad.md": "identidad.md",
    "mensajeria.md": "mensajeria.md",
    "rutas.json": "eventos/rutas.json",
    "ci.md": "ci.md",
    "variables.md": "variables.md",
}


class ContractCopyTest(unittest.TestCase):
    def test_every_copy_is_listed(self):
        self.assertEqual(sorted(item.name for item in CONTRACT_COPY.iterdir()), sorted(SOURCES))

    @unittest.skipIf(contract_directory() is None, "el contrato no está disponible aquí")
    def test_copies_match_the_contract(self):
        for name, source in SOURCES.items():
            with self.subTest(name):
                self.assertEqual(
                    (CONTRACT_COPY / name).read_text(encoding="utf-8"),
                    (contract_directory() / source).read_text(encoding="utf-8"),
                )


if __name__ == "__main__":
    unittest.main()
