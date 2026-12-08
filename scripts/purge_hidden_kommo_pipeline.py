#!/usr/bin/env python3
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'beintaskbot-main'))
from tenant_hidden_kommo_pipeline_purge import main

if __name__=='__main__':
    raise SystemExit(main())
