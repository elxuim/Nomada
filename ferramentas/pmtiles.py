"""Leitura e extração de ficheiros PMTiles (versão 3), só com a biblioteca padrão.

Permite recortar uma região (ex.: Portugal) do mapa-mundo publicado pela
Protomaps, lendo apenas os bocados necessários através de pedidos HTTP Range.

Especificação: https://github.com/protomaps/PMTiles/blob/main/spec/v3/spec.md
"""

import gzip
import io
import math
import os
import struct
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

HEADER_LEN = 127
ROOT_MAX = 16384 - HEADER_LEN
USER_AGENT = "nomada/1.0"


# ---------------------------------------------------------------- tile ids

def _rotate(n, x, y, rx, ry):
    if ry == 0:
        if rx == 1:
            x = n - 1 - x
            y = n - 1 - y
        x, y = y, x
    return x, y


def zxy_to_id(z, x, y):
    acc = ((1 << (2 * z)) - 1) // 3
    d = 0
    s = 1 << (z - 1) if z > 0 else 0
    while s > 0:
        rx = 1 if (x & s) else 0
        ry = 1 if (y & s) else 0
        d += s * s * ((3 * rx) ^ ry)
        x, y = _rotate(s, x, y, rx, ry)
        s >>= 1
    return acc + d


def id_to_zxy(tile_id):
    z = 0
    acc = 0
    while True:
        n = 1 << (2 * z)
        if acc + n > tile_id:
            break
        acc += n
        z += 1
    t = tile_id - acc
    x = y = 0
    s = 1
    size = 1 << z
    while s < size:
        rx = 1 & (t // 2)
        ry = 1 & (t ^ rx)
        x, y = _rotate(s, x, y, rx, ry)
        x += s * rx
        y += s * ry
        t //= 4
        s <<= 1
    return z, x, y


def lonlat_to_tile(lon, lat, z):
    n = 1 << z
    lat = max(min(lat, 85.0511), -85.0511)
    x = int((lon + 180.0) / 360.0 * n)
    r = math.radians(lat)
    y = int((1.0 - math.asinh(math.tan(r)) / math.pi) / 2.0 * n)
    return min(max(x, 0), n - 1), min(max(y, 0), n - 1)


def tile_to_lonlat(z, x, y):
    """Canto noroeste do mosaico (x, y podem ser fracionários)."""
    n = 1 << z
    lon = x / n * 360.0 - 180.0
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return lon, lat


# ---------------------------------------------------------------- varints

def _read_varint(buf, pos):
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if b < 0x80:
            return result, pos
        shift += 7


def _write_varint(out, v):
    while v >= 0x80:
        out.append((v & 0x7F) | 0x80)
        v >>= 7
    out.append(v)


# ---------------------------------------------------------------- header

class Header:
    FIELDS = (
        "root_offset", "root_length", "metadata_offset", "metadata_length",
        "leaf_offset", "leaf_length", "data_offset", "data_length",
        "addressed_tiles", "tile_entries", "tile_contents",
    )

    @classmethod
    def parse(cls, b):
        if b[:7] != b"PMTiles" or b[7] != 3:
            raise ValueError("Não é um ficheiro PMTiles v3")
        h = cls()
        vals = struct.unpack_from("<11Q", b, 8)
        for k, v in zip(cls.FIELDS, vals):
            setattr(h, k, v)
        (h.clustered, h.internal_compression, h.tile_compression, h.tile_type,
         h.min_zoom, h.max_zoom) = struct.unpack_from("<6B", b, 96)
        (h.min_lon, h.min_lat, h.max_lon, h.max_lat) = (
            v / 1e7 for v in struct.unpack_from("<4i", b, 102))
        h.center_zoom = b[118]
        h.center_lon, h.center_lat = (v / 1e7 for v in struct.unpack_from("<2i", b, 119))
        return h

    def serialize(self):
        b = bytearray(b"PMTiles\x03")
        b += struct.pack("<11Q", *(getattr(self, k) for k in self.FIELDS))
        b += struct.pack("<6B", self.clustered, self.internal_compression,
                         self.tile_compression, self.tile_type,
                         self.min_zoom, self.max_zoom)
        b += struct.pack("<4i", *(int(round(v * 1e7)) for v in
                                  (self.min_lon, self.min_lat, self.max_lon, self.max_lat)))
        b += struct.pack("<B2i", self.center_zoom,
                         int(round(self.center_lon * 1e7)), int(round(self.center_lat * 1e7)))
        assert len(b) == HEADER_LEN
        return bytes(b)


# ---------------------------------------------------------------- directories

def _decompress(data, compression):
    if compression in (0, 1):
        return data
    if compression == 2:
        return gzip.decompress(data)
    raise ValueError(f"Compressão não suportada: {compression}")


def parse_directory(data):
    """Devolve lista de [tile_id, offset, length, run_length]."""
    n, pos = _read_varint(data, 0)
    entries = [[0, 0, 0, 0] for _ in range(n)]
    last = 0
    for e in entries:
        d, pos = _read_varint(data, pos)
        last += d
        e[0] = last
    for e in entries:
        e[3], pos = _read_varint(data, pos)
    for e in entries:
        e[2], pos = _read_varint(data, pos)
    for i, e in enumerate(entries):
        v, pos = _read_varint(data, pos)
        if v == 0 and i > 0:
            e[1] = entries[i - 1][1] + entries[i - 1][2]
        else:
            e[1] = v - 1
    return entries


def serialize_directory(entries):
    out = bytearray()
    _write_varint(out, len(entries))
    last = 0
    for e in entries:
        _write_varint(out, e[0] - last)
        last = e[0]
    for e in entries:
        _write_varint(out, e[3])
    for e in entries:
        _write_varint(out, e[2])
    for i, e in enumerate(entries):
        if i > 0 and e[1] == entries[i - 1][1] + entries[i - 1][2]:
            _write_varint(out, 0)
        else:
            _write_varint(out, e[1] + 1)
    return gzip.compress(bytes(out), mtime=0)


def build_directories(entries):
    """Devolve (root_bytes, leaves_bytes) com a raiz a caber nos primeiros 16 KB."""
    root = serialize_directory(entries)
    if len(root) <= ROOT_MAX:
        return root, b""
    leaf_size = 4096
    while True:
        leaves = bytearray()
        root_entries = []
        for i in range(0, len(entries), leaf_size):
            chunk = entries[i:i + leaf_size]
            data = serialize_directory(chunk)
            root_entries.append([chunk[0][0], len(leaves), len(data), 0])
            leaves += data
        root = serialize_directory(root_entries)
        if len(root) <= ROOT_MAX:
            return root, bytes(leaves)
        leaf_size *= 2


# ---------------------------------------------------------------- sources

class Source:
    """Fonte de bytes: ficheiro local ou URL (pedidos HTTP Range)."""

    def __init__(self, path_or_url):
        self.url = path_or_url if "://" in path_or_url else None
        self.path = None if self.url else path_or_url
        self.bytes_read = 0

    def read(self, offset, length, tries=6):
        if length == 0:
            return b""
        if self.path:
            with open(self.path, "rb") as f:
                f.seek(offset)
                return f.read(length)
        for attempt in range(tries):
            try:
                req = urllib.request.Request(self.url, headers={
                    "Range": f"bytes={offset}-{offset + length - 1}",
                    "User-Agent": USER_AGENT,
                })
                # prazo total generoso (mín. ~30 KB/s), para não ficar preso
                prazo = time.time() + 60 + length / 30_000
                partes = []
                recebido = 0
                with urllib.request.urlopen(req, timeout=30) as r:
                    if r.status != 206:
                        raise IOError(f"O servidor não aceitou pedido parcial (HTTP {r.status})")
                    while recebido < length:
                        bloco = r.read(min(1 << 18, length - recebido))
                        if not bloco:
                            break
                        partes.append(bloco)
                        recebido += len(bloco)
                        if time.time() > prazo:
                            raise IOError("Ligação demasiado lenta")
                data = b"".join(partes)
                if len(data) != length:
                    raise IOError("Resposta incompleta")
                self.bytes_read += length
                return data
            except Exception:
                if attempt == tries - 1:
                    raise
                time.sleep(2 * (attempt + 1))


def _em_paralelo(funcao, itens, threads):
    """Como ThreadPoolExecutor.map, mas com poucos pedidos em curso de cada vez
    (não acumula o mapa inteiro em memória) e mantendo a ordem."""
    import collections
    import itertools
    itens = iter(itens)
    with ThreadPoolExecutor(threads) as ex:
        fila = collections.deque(ex.submit(funcao, x)
                                 for x in itertools.islice(itens, threads * 2))
        while fila:
            resultado = fila.popleft().result()
            for x in itertools.islice(itens, 1):
                fila.append(ex.submit(funcao, x))
            yield resultado


class Reader:
    def __init__(self, path_or_url):
        self.src = Source(path_or_url)
        self.header = Header.parse(self.src.read(0, HEADER_LEN))
        h = self.header
        self.root = parse_directory(_decompress(
            self.src.read(h.root_offset, h.root_length), h.internal_compression))

    def metadata_raw(self):
        h = self.header
        return self.src.read(h.metadata_offset, h.metadata_length)

    def metadata(self):
        import json
        return json.loads(_decompress(self.metadata_raw(), self.header.internal_compression))

    def iter_entries(self):
        """Percorre todas as entradas de mosaicos (desce às folhas)."""
        h = self.header
        stack = [iter(self.root)]
        while stack:
            for e in stack[-1]:
                if e[3] == 0:
                    data = self.src.read(h.leaf_offset + e[1], e[2])
                    stack.append(iter(parse_directory(
                        _decompress(data, h.internal_compression))))
                    break
                yield e
            else:
                stack.pop()

    def tile_data(self, offset, length):
        return self.src.read(self.header.data_offset + offset, length)

    def decompress_tile(self, data):
        return _decompress(data, self.header.tile_compression)


# ---------------------------------------------------------------- extract

def wanted_tile_ids(bboxes, min_zoom, max_zoom):
    """Ids (ordenados) dos mosaicos que cobrem as caixas (lon0, lat0, lon1, lat1)."""
    ids = set()
    for z in range(min_zoom, max_zoom + 1):
        for (lon0, lat0, lon1, lat1) in bboxes:
            x0, y0 = lonlat_to_tile(lon0, lat1, z)
            x1, y1 = lonlat_to_tile(lon1, lat0, z)
            for x in range(x0, x1 + 1):
                for y in range(y0, y1 + 1):
                    ids.add(zxy_to_id(z, x, y))
    return sorted(ids)


def _merge_ranges(items, max_gap, max_size):
    """items: lista ordenada de (offset, length). Junta em blocos contínuos."""
    blocks = []
    for off, ln in items:
        if blocks:
            b = blocks[-1]
            end = b[0] + b[1]
            if off - end <= max_gap and (off + ln - b[0]) <= max_size:
                b[1] = max(end, off + ln) - b[0]
                b[2].append((off, ln))
                continue
        blocks.append([off, ln, [(off, ln)]])
    return blocks


class _Throttled:
    """Mostra o progresso na mesma linha, no máximo 2 vezes por segundo."""

    def __init__(self):
        self.last = 0.0

    def __call__(self, msg, force=False):
        now = time.time()
        if force or now - self.last > 0.5 or not msg.startswith(("Mapa:", "Índice")):
            self.last = now
            sys.stderr.write("\r" + msg[:100].ljust(100))
            sys.stderr.flush()


def extract(source, output, bboxes, max_zoom=15, threads=8, log=None, dry_run=False):
    log = log or _Throttled()
    rd = Reader(source)
    h = rd.header
    max_zoom = min(max_zoom, h.max_zoom)
    min_zoom = h.min_zoom

    log("A calcular os mosaicos da região...")
    wanted = wanted_tile_ids(bboxes, min_zoom, max_zoom)
    lo, hi = wanted[0], wanted[-1]
    import bisect

    def any_wanted(a, b):  # existe id desejado em [a, b) ?
        i = bisect.bisect_left(wanted, a)
        return i < len(wanted) and wanted[i] < b

    # 1) descobrir quais as pastas-folha necessárias
    log("A ler o índice do mapa...")
    out_entries = []  # [tile_id, src_offset, length, run_length]

    def collect(entries, leaf_jobs):
        for i, e in enumerate(entries):
            nxt = entries[i + 1][0] if i + 1 < len(entries) else (1 << 62)
            if e[3] == 0:
                if any_wanted(e[0], nxt):
                    leaf_jobs.append((e[1], e[2]))
            else:
                start, end = e[0], e[0] + e[3]
                j = bisect.bisect_left(wanted, start)
                while j < len(wanted) and wanted[j] < end:
                    out_entries.append([wanted[j], e[1], e[2], 1])
                    j += 1

    level = [rd.root]
    depth = 0
    while level:
        jobs = []
        for d in level:
            collect(d, jobs)
        jobs.sort()
        level = []
        if jobs:
            depth += 1
            blocks = _merge_ranges(jobs, max_gap=256 * 1024, max_size=8 << 20)

            def fetch(b):
                return b, rd.src.read(h.leaf_offset + b[0], b[1])

            done = 0
            for b, data in _em_paralelo(fetch, blocks, threads):
                for off, ln in b[2]:
                    part = data[off - b[0]: off - b[0] + ln]
                    level.append(parse_directory(_decompress(part, h.internal_compression)))
                done += 1
                log(f"Índice (nível {depth}): {done}/{len(blocks)} blocos")

    out_entries.sort()
    if not out_entries:
        raise ValueError("Nenhum mosaico encontrado na região")

    # 2) descarregar os dados (sem repetir conteúdos iguais)
    uniq = sorted({(e[1], e[2]) for e in out_entries})
    total = sum(ln for _, ln in uniq)
    if dry_run:
        log(f"Estimativa: {total / 1e6:,.0f} MB, {len(out_entries):,} mosaicos.")
        sys.stderr.write("\n")
        return total
    blocks = _merge_ranges(uniq, max_gap=64 * 1024, max_size=4 << 20)
    new_offset = {}
    tmp_data = output + ".dados.tmp"
    written = 0
    t0 = time.time()

    def fetch_data(b):
        return b, rd.tile_data(b[0], b[1])

    with open(tmp_data, "wb") as f:
        for b, data in _em_paralelo(fetch_data, blocks, threads):
            for off, ln in b[2]:
                new_offset[(off, ln)] = written
                f.write(data[off - b[0]: off - b[0] + ln])
                written += ln
            speed = written / max(time.time() - t0, 0.1) / 1e6
            log(f"Mapa: {written / 1e6:,.0f} / {total / 1e6:,.0f} MB ({speed:.1f} MB/s)")

    # 3) entradas finais, juntando sequências com o mesmo conteúdo
    final = []
    for tid, off, ln, _ in out_entries:
        no = new_offset[(off, ln)]
        if final and final[-1][1] == no and final[-1][0] + final[-1][3] == tid:
            final[-1][3] += 1
        else:
            final.append([tid, no, ln, 1])

    root, leaves = build_directories(final)
    meta = rd.metadata_raw()

    nh = Header()
    nh.root_offset = HEADER_LEN
    nh.root_length = len(root)
    nh.metadata_offset = nh.root_offset + nh.root_length
    nh.metadata_length = len(meta)
    nh.leaf_offset = nh.metadata_offset + nh.metadata_length
    nh.leaf_length = len(leaves)
    nh.data_offset = nh.leaf_offset + nh.leaf_length
    nh.data_length = written
    nh.addressed_tiles = len(out_entries)
    nh.tile_entries = len(final)
    nh.tile_contents = len(uniq)
    nh.clustered = 1
    nh.internal_compression = h.internal_compression
    nh.tile_compression = h.tile_compression
    nh.tile_type = h.tile_type
    nh.min_zoom = min_zoom
    nh.max_zoom = max_zoom
    nh.min_lon = min(b[0] for b in bboxes)
    nh.min_lat = min(b[1] for b in bboxes)
    nh.max_lon = max(b[2] for b in bboxes)
    nh.max_lat = max(b[3] for b in bboxes)
    c = bboxes[0]
    nh.center_zoom = 6
    nh.center_lon = (c[0] + c[2]) / 2
    nh.center_lat = (c[1] + c[3]) / 2

    tmp_out = output + ".tmp"
    with open(tmp_out, "wb") as f:
        f.write(nh.serialize())
        f.write(root)
        f.write(meta)
        f.write(leaves)
        with open(tmp_data, "rb") as d:
            while True:
                chunk = d.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
    os.remove(tmp_data)
    os.replace(tmp_out, output)
    log(f"Mapa concluído: {os.path.getsize(output) / 1e6:,.0f} MB, "
        f"{len(out_entries):,} mosaicos.")
    sys.stderr.write("\n")
    return output
