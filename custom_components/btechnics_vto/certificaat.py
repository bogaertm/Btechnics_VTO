"""Let op het certificaat van de deurtoestellen (27/12/2026, melding van Aikido).

De toestellen maken hun certificaat zelf, dus "geldig" zoals bij een website kan niet. Wel kan HA onthouden welk
certificaat een toestel toont en het melden als dat plots verandert: na een update of vervanging is dat normaal,
anders zit er misschien een ander toestel tussen. Keuze Matthias 27/12/2026: melden en blijven werken. Deze controle
houdt dus nooit een deur tegen; ook een fout bij de controle zelf niet.
"""
from __future__ import annotations

import hashlib
import logging
import socket
import ssl
from collections.abc import Callable
from datetime import timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)
OPSLAG = "btechnics_vto_certificaten"
ELKE = timedelta(hours=6)


def lees_vingerafdruk(host: str, context: ssl.SSLContext, poort: int = 443, timeout: float = 5) -> str:
    """Sha256 van het certificaat dat het toestel toont. Stuurt geen gebruiker of wachtwoord. Draait in de executor."""
    with socket.create_connection((host, poort), timeout=timeout) as s:
        with context.wrap_socket(s, server_hostname=host) as t:
            return hashlib.sha256(t.getpeercert(binary_form=True)).hexdigest()


class CertificaatWacht:
    def __init__(self, hass: HomeAssistant, context: ssl.SSLContext, melden: Callable[[str, str], None]) -> None:
        self.hass, self._context, self._melden = hass, context, melden
        self._store: Store = Store(hass, 1, OPSLAG)
        self.gekend: dict[str, dict] | None = None

    async def async_controleer(self, sleutel: str, naam: str, host: str) -> str:
        """'nieuw', 'gelijk', 'gewijzigd' of 'onbekend' (toestel niet bereikbaar). Gooit nooit een fout."""
        try:
            if self.gekend is None:
                self.gekend = await self._store.async_load() or {}
            naam_host, _, poort = host.partition(":")
            nu = await self.hass.async_add_executor_job(lees_vingerafdruk, naam_host, self._context, int(poort or 443))
            oud = self.gekend.get(sleutel)
            if oud and oud["host"] == host and oud["sha256"] == nu:
                return "gelijk"
            nieuw = not oud or oud["host"] != host   # eerste keer, of een ander adres ingesteld: gewoon onthouden
            self.gekend[sleutel] = {"host": host, "sha256": nu, "sinds": dt_util.now().isoformat()}
            await self._store.async_save(self.gekend)
            if nieuw:
                return "nieuw"
            _LOGGER.warning("%s (%s) toont een ander certificaat dan voorheen", naam, host)
            self._melden(sleutel, f"**{naam}** ({host}) toont een ander certificaat dan voorheen. Is het toestel net bijgewerkt, "
                                  "hersteld of vervangen, dan is dat normaal. Weet je van niets, kijk dan na of er geen vreemd toestel "
                                  f"op het netwerk zit. De deur blijft gewoon werken. Nieuwe vingerafdruk: {nu[:16]}")
            return "gewijzigd"
        except Exception as e:  # noqa: BLE001  de controle mag nooit iets tegenhouden
            _LOGGER.debug("Certificaat van %s (%s) niet kunnen lezen: %s", naam, host, e)
            return "onbekend"
