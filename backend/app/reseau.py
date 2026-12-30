"""Connexions sortantes. Les adresses sont saisies par le public : aucune ne doit mener à un réseau interne.

La vérification se fait au moment de se connecter, sur l'adresse IP réellement utilisée. Elle couvre donc aussi
les redirections et un domaine qui changerait d'adresse après son enregistrement."""
import asyncio
import ipaddress
import socket

import httpcore
import httpx

from .config import AGENT


def adresses_publiques(hote, port=443):
    """Adresses IP d'un hôte, IPv4 d'abord. OSError si l'une d'elles n'est pas publique."""
    try:
        ips = list(dict.fromkeys(i[4][0].split("%")[0] for i in socket.getaddrinfo(hote, port, type=socket.SOCK_STREAM)))
    except UnicodeError:
        raise OSError("nom de domaine invalide") from None
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise PermissionError("adresse non publique")
    return sorted(ips, key=lambda ip: ":" in ip)


class _Reseau(httpcore.AnyIOBackend):
    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):  # noqa: ASYNC109 — signature imposée par httpcore
        try:
            ips = await asyncio.to_thread(adresses_publiques, host, port)
        except OSError as e:
            raise httpcore.ConnectError(str(e)) from None
        for i, ip in enumerate(ips):
            try:
                return await super().connect_tcp(ip, port, timeout, local_address, socket_options)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if i == len(ips) - 1:
                    raise


def client(limits=None, **kw):
    transport = httpx.AsyncHTTPTransport(limits=limits or httpx.Limits(max_connections=20))
    transport._pool._network_backend = _Reseau()  # httpx n'expose pas ce réglage ; un test vérifie qu'il agit
    return httpx.AsyncClient(transport=transport, headers={"User-Agent": AGENT}, timeout=15, **kw)


def connecter(hote, port=443):
    """Même garantie pour les contrôles qui ouvrent directement une connexion."""
    return socket.create_connection((adresses_publiques(hote, port)[0], port), timeout=10)


async def lire(c, url, taille=65536, **kw):
    """Lit au plus `taille` octets : une page énorme ne doit pas remplir la mémoire."""
    corps = b""
    async with c.stream("GET", url, **kw) as r:
        async for bloc in r.aiter_bytes():
            corps += bloc
            if len(corps) >= taille:
                break
    return r, corps
