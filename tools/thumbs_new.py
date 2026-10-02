#!/usr/bin/env python3
"""Thumbnail the planner's 'new' PC images (main archive and DC overlay) and
match them to Vita images. Output: out/newimg_match.tsv"""
import csv
from imgmap import cached
from nnmatch import match

if __name__ == '__main__':
    rows = [r for r in csv.DictReader(open('out/port_plan.tsv'), delimiter='\t')
            if r['action'] == 'new' and r['head'] == '000445']
    main = [(r['off'], int(r['off'], 16), int(r['size'], 16)) for r in rows if r['kind'] == 'main']
    ovl = [(r['off'], int(r['off'], 16) & 0x3FFFFFFF, int(r['size'], 16)) for r in rows if r['kind'] == 'ovl']
    cached('out/thumbs_pc_newmain.json', main, 'input/pc/muvluv16.rio')
    cached('out/thumbs_pc_newovl.json', ovl, 'input/dc/muvluv16.rio.drcruo1')
    match('out/thumbs_pc_newmain.json', 'out/newimg_match_main.tsv')
    match('out/thumbs_pc_newovl.json', 'out/newimg_match_ovl.tsv')
