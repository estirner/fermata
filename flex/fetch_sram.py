"""IHP's SRAM models (Apache-2.0), from the PDK commit the layout used, into the directory given."""
import os
import sys
import urllib.request

BASE = 'https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/2bbec755/ihp-sg13g2/libs.ref/sg13g2_sram/verilog/'
os.makedirs(sys.argv[1], exist_ok=True)
for m in ('RM_IHPSG13_1P_1024x16_c2_bm_bist.v', 'RM_IHPSG13_1P_512x32_c2_bm_bist.v', 'RM_IHPSG13_2P_64x32_c2.v',
          'RM_IHPSG13_1P_core_behavioral_bm_bist.v', 'RM_IHPSG13_2P_core_behavioral_ideal.v'):
    if not os.path.exists(os.path.join(sys.argv[1], m)):
        urllib.request.urlretrieve(BASE + m, os.path.join(sys.argv[1], m))
