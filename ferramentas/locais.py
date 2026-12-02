"""Cria um índice pesquisável de locais (localidades e pontos de interesse)
a partir de um mapa PMTiles da Protomaps, para pesquisa offline no painel.

Uso: python3 locais.py mapa.pmtiles locais.tsv
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pmtiles  # noqa: E402

# Categorias de pontos de interesse a guardar (kind da Protomaps -> nome PT)
POIS = {
    "hospital": "Hospital", "clinic": "Clínica", "doctors": "Médico",
    "pharmacy": "Farmácia", "dentist": "Dentista", "veterinary": "Veterinário",
    "fire_station": "Bombeiros", "police": "Polícia", "townhall": "Câmara/Junta",
    "drinking_water": "Água potável", "water_point": "Água potável",
    "spring": "Nascente", "fountain": "Fonte", "well": "Poço",
    "shelter": "Abrigo", "fuel": "Combustível", "supermarket": "Supermercado",
    "marketplace": "Mercado", "convenience": "Mercearia", "bakery": "Padaria",
    "school": "Escola", "university": "Universidade", "college": "Escola superior",
    "library": "Biblioteca", "post_office": "Correios", "bank": "Banco",
    "atm": "Multibanco", "place_of_worship": "Igreja/Templo",
    "train_station": "Estação de comboios", "station": "Estação",
    "bus_station": "Terminal de autocarros", "ferry_terminal": "Terminal fluvial",
    "aerodrome": "Aeródromo", "airport": "Aeroporto", "harbour": "Porto",
    "marina": "Marina", "hardware": "Drogaria", "doityourself": "Bricolage",
    "camp_site": "Parque de campismo", "peak": "Pico", "volcano": "Vulcão",
    "hotel": "Hotel", "hostel": "Hostel", "community_centre": "Centro comunitário",
    "social_facility": "Apoio social", "military": "Militar",
    "ranger_station": "Posto florestal", "lighthouse": "Farol",
    "beach": "Praia", "park": "Parque", "nature_reserve": "Reserva natural",
    "national_park": "Parque natural", "forest": "Floresta", "cave_entrance": "Gruta",
    "castle": "Castelo", "museum": "Museu", "stadium": "Estádio",
}
PLACES = {
    "country": "País", "region": "Região", "county": "Concelho",
    "locality": "Localidade", "neighbourhood": "Bairro", "macrohood": "Zona",
    "borough": "Freguesia", "island": "Ilha",
}
SUBKINDS = {"city": "Cidade", "town": "Vila", "village": "Aldeia", "hamlet": "Lugar",
            "suburb": "Bairro", "quarter": "Bairro", "isolated_dwelling": "Casal"}


# ---------------------------------------------------------------- protobuf

def _varint(b, p):
    r = s = 0
    while True:
        c = b[p]
        p += 1
        r |= (c & 0x7F) << s
        if c < 0x80:
            return r, p
        s += 7


def _fields(b):
    """Itera (campo, tipo, valor) de uma mensagem protobuf."""
    p = 0
    n = len(b)
    while p < n:
        key, p = _varint(b, p)
        f, t = key >> 3, key & 7
        if t == 0:
            v, p = _varint(b, p)
        elif t == 2:
            ln, p = _varint(b, p)
            v = b[p:p + ln]
            p += ln
        elif t == 1:
            v = b[p:p + 8]
            p += 8
        elif t == 5:
            v = b[p:p + 4]
            p += 4
        else:
            raise ValueError("protobuf inválido")
        yield f, t, v


def _packed(b):
    out = []
    p = 0
    while p < len(b):
        v, p = _varint(b, p)
        out.append(v)
    return out


def _value(b):
    import struct
    for f, t, v in _fields(b):
        if f == 1:
            return bytes(v).decode("utf-8", "replace")
        if f == 2:
            return struct.unpack("<f", v)[0]
        if f == 3:
            return struct.unpack("<d", v)[0]
        if f in (4, 5):
            return v
        if f == 6:
            return (v >> 1) ^ -(v & 1)
        if f == 7:
            return bool(v)
    return None


def decode_points(tile, wanted_layers):
    """Devolve {camada: [(props, x, y, extent)]} só para pontos das camadas pedidas."""
    result = {}
    mv = memoryview(tile)
    for f, t, layer in _fields(mv):
        if f != 3:
            continue
        name = None
        feats = []
        keys = []
        vals = []
        extent = 4096
        for lf, lt, lv in _fields(layer):
            if lf == 1:
                name = bytes(lv).decode()
                if name not in wanted_layers:
                    break
            elif lf == 2:
                feats.append(lv)
            elif lf == 3:
                keys.append(bytes(lv).decode())
            elif lf == 4:
                vals.append(lv)
            elif lf == 5:
                extent = lv
        if name not in wanted_layers:
            continue
        vals = [_value(v) for v in vals]
        out = result.setdefault(name, [])
        for feat in feats:
            tags = geom = None
            gtype = 0
            for ff, ft, fv in _fields(feat):
                if ff == 2:
                    tags = _packed(fv) if ft == 2 else [fv]
                elif ff == 3:
                    gtype = fv
                elif ff == 4:
                    geom = _packed(fv)
            if gtype != 1 or not geom or len(geom) < 3:
                continue
            x = (geom[1] >> 1) ^ -(geom[1] & 1)
            y = (geom[2] >> 1) ^ -(geom[2] & 1)
            props = {}
            if tags:
                for i in range(0, len(tags) - 1, 2):
                    props[keys[tags[i]]] = vals[tags[i + 1]]
            out.append((props, x, y, extent))
    return result


# ---------------------------------------------------------------- main

def build(mapa, destino, log=print):
    rd = pmtiles.Reader(mapa)
    maxz = rd.header.max_zoom
    seen = {}
    n_tiles = 0
    t0 = time.time()
    done_offsets = set()
    for tid, off, ln, run in rd.iter_entries():
        z, x, y = pmtiles.id_to_zxy(tid)
        # localidades a partir do zoom 12; pontos de interesse só no zoom máximo
        if z < 12:
            continue
        if off in done_offsets:  # conteúdo repetido (ex.: mar)
            continue
        done_offsets.add(off)
        layers = ("places", "pois") if z == maxz else ("places",)
        data = rd.decompress_tile(rd.tile_data(off, ln))
        n_tiles += 1
        for layer, feats in decode_points(data, layers).items():
            for props, px, py, ext in feats:
                if px < 0 or py < 0 or px > ext or py > ext:
                    continue  # fora do mosaico (repetido nos vizinhos)
                nome = props.get("name:pt") or props.get("name")
                if not nome:
                    continue
                kind = props.get("kind", "")
                if layer == "pois":
                    cat = POIS.get(kind)
                    if not cat:
                        continue
                else:
                    cat = SUBKINDS.get(props.get("kind_detail", "")) or PLACES.get(kind)
                    if not cat:
                        continue
                lon, lat = pmtiles.tile_to_lonlat(z, x + px / ext, y + py / ext)
                chave = (nome, cat, round(lon, 3), round(lat, 3))
                if chave in seen:
                    continue
                pop = props.get("population") or 0
                rank = 0 if layer == "places" else 1
                seen[chave] = (rank, -int(pop) if isinstance(pop, (int, float)) else 0,
                               nome, cat, round(lon, 5), round(lat, 5))
        if n_tiles % 2000 == 0:
            sys.stderr.write(f"\rÍndice de locais: {n_tiles:,} mosaicos, "
                             f"{len(seen):,} locais ({time.time() - t0:.0f}s)   ")
            sys.stderr.flush()
    sys.stderr.write("\n")
    linhas = sorted(seen.values())
    tmp = destino + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        for _, _, nome, cat, lon, lat in linhas:
            nome = nome.replace("\t", " ").replace("\n", " ")
            f.write(f"{nome}\t{cat}\t{lon}\t{lat}\n")
    os.replace(tmp, destino)
    log(f"Índice de locais criado: {len(linhas):,} locais.")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print(__doc__)
        sys.exit(1)
    build(sys.argv[1], sys.argv[2])
