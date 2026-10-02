#!/usr/bin/env python3
"""Map DC-overridden images to Vita slots by thumbnail-matching their *stock*
content (ruo1 override if present, else the PC main body).
Output: out/dcimg_match.tsv"""
import csv
from imgmap import cached
from nnmatch import match
from ovltable import read_table
from rio import Ocean
from r6ti import parse_header

if __name__ == '__main__':
    dc = Ocean('input/dc/muvluv16.rio.drcruo1'); pc = Ocean('input/pc/muvluv16.rio')
    R = {x: (o, s) for x, o, s in read_table('input/pc/muvluv16.rio.ruo1')[0]}
    main_items, ovl_items = [], []
    for x, o, s in read_table('input/dc/muvluv16.rio.drcruo1')[0]:
        if dc.read(o * 2, 3).hex() != '000445':
            continue
        if x in R:
            ovl_items.append((hex(x), R[x][0], R[x][1]))
        else:
            H = parse_header(pc.read(x * 2, 4096))
            main_items.append((hex(x), x, H['data'] + H['datasize'] + 2))
    cached('out/thumbs_dcstock_main.json', main_items, 'input/pc/muvluv16.rio')
    cached('out/thumbs_dcstock_ovl.json', ovl_items, 'input/pc/muvluv16.rio.ruo1')
    match('out/thumbs_dcstock_main.json', 'out/dcimg_match_main.tsv')
    match('out/thumbs_dcstock_ovl.json', 'out/dcimg_match_ovl.tsv')
