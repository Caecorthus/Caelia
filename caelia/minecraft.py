import asyncio
import json
import re
import socket
from dataclasses import dataclass
from ipaddress import ip_address
from time import perf_counter

import dns.asyncresolver
import dns.resolver

JAVA_PORT = 25565
TIMEOUT_SECONDS = 4
# Java status strings contain at most 32767 characters, plus packet framing.
MAX_PACKET_BYTES = 128 * 1024
# Leave room for the address and counts even with 16-character names.
MAX_PLAYER_IDS = 64
DOMAIN = re.compile(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", re.I | re.ASCII)
PLAYER_ID = re.compile(r"[A-Za-z0-9_]{1,16}")


@dataclass(frozen=True)
class Status:
    latency_ms: int
    online: int
    maximum: int
    players: tuple[str, ...]


def public_ip(value: str) -> str:
    ip = ip_address(value)
    if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local:
        raise ValueError("Not a public IP")
    return str(ip)


def parse_address(address: str) -> tuple[str, int | None]:
    match = re.fullmatch(r"(?:\[([a-fA-F0-9:]+)\]|([^:\[\]]+))(?::([0-9]{1,5}))?", address)
    if not match or len(address) > 253:
        raise ValueError("Invalid address")
    ipv6, host, port = match.groups()
    if port and not 1 <= int(port) <= 65535:
        raise ValueError("Invalid port")
    if ipv6 or not DOMAIN.fullmatch(host):
        host = public_ip(ipv6 or host)
    return host, int(port) if port else None


async def endpoint(host: str, port: int | None) -> tuple[str, int]:
    if not DOMAIN.fullmatch(host):
        return host, port or JAVA_PORT
    if port is None:
        try:
            records = await dns.asyncresolver.resolve(f"_minecraft._tcp.{host}.", "SRV")
            target = min(records, key=lambda record: record.priority)
            host = target.target.to_text(omit_final_dot=True)
            port = target.port
            if not DOMAIN.fullmatch(host) or not port:
                raise ValueError("Invalid SRV target")
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            port = JAVA_PORT
    # Pin the validated address for this connection, including after SRV resolution.
    addresses = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return public_ip(addresses[0][4][0]), port


def varint(number: int) -> bytes:
    result = bytearray()
    while number >= 128:
        result.append((number & 127) | 128)
        number >>= 7
    result.append(number)
    return bytes(result)


async def read_varint(reader: asyncio.StreamReader) -> int:
    value = 0
    for shift in range(0, 35, 7):
        byte = (await reader.readexactly(1))[0]
        value |= (byte & 127) << shift
        if byte < 128:
            return value
    raise ValueError("Invalid VarInt")


async def read_status(reader: asyncio.StreamReader) -> bytes:
    size = await read_varint(reader)
    if not 2 <= size <= MAX_PACKET_BYTES or await reader.readexactly(1) != b"\x00":
        raise ValueError("Invalid status packet")
    length = await read_varint(reader)
    if 1 + len(varint(length)) + length != size:
        raise ValueError("Invalid status length")
    return await reader.readexactly(length)


def decode_status(payload: bytes, latency_ms: int) -> Status:
    players = json.loads(payload)["players"]
    online, maximum = players["online"], players["max"]
    if not all(type(n) is int and 0 <= n <= 2**31 - 1 for n in (online, maximum)):
        raise ValueError("Invalid player counts")
    names = []
    for entry in players.get("sample") or []:
        if len(names) >= min(online, MAX_PLAYER_IDS):
            break
        name = entry.get("name") if isinstance(entry, dict) else None
        if isinstance(name, str) and PLAYER_ID.fullmatch(name) and name not in names:
            names.append(name)
    return Status(latency_ms, online, maximum, tuple(names))


async def query(address: str) -> Status:
    host, requested_port = parse_address(address)
    async with asyncio.timeout(TIMEOUT_SECONDS):
        ip, port = await endpoint(host, requested_port)
        reader, writer = await asyncio.open_connection(ip, port)
        try:
            # Java status handshake: protocol 47, original virtual host, port, next state 1.
            name = host.encode("ascii")
            handshake = b"\x00\x2f" + varint(len(name)) + name + port.to_bytes(2) + b"\x01"
            start = perf_counter()
            writer.write(varint(len(handshake)) + handshake + b"\x01\x00")
            await writer.drain()
            payload = await read_status(reader)
            return decode_status(payload, round((perf_counter() - start) * 1000))
        finally:
            writer.close()
