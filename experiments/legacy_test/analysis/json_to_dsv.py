"""把 L2 测试 JSON 结果转换成 DSV / Markdown 表格写到 result/ 目录

输出（仅 L2，原 L1 分支已删除）：
  - summary{tag}.dsv          — 每张图一行汇总
  - l2_connections{tag}.dsv   — L2 每条 interface 一行（原始字段）
  - l2_table{tag}.dsv         — 紧凑中文表（`;` 分隔）
  - l2_table{tag}.md          — Markdown 表

迁移自根目录的 json_to_dsv.py：
  1. 删除所有 L1 输出（l1_pins / l1_table / l1_md / dcu_list 处理）
  2. normalize_record 改为读取新 runner 输出（image/overall_success/parsed_data/...）
  3. L2 字段映射改为新 schema：ecu_type / interface / connected_device / connector / index
"""
import json
import sys
import re
from pathlib import Path
from datetime import datetime

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config import settings

DELIM = '|'
TABLE_DELIM = ';'
RESULT_DIR = settings.TEST_RESULTS_DIR
RESULT_DIR.mkdir(parents=True, exist_ok=True)


def clean(v, delim: str = DELIM) -> str:
    """转字符串，去掉分隔符和换行避免破坏 DSV 结构。"""
    if v is None:
        return ''
    s = str(v).replace(delim, '/').replace('\n', ' ').replace('\r', ' ').strip()
    return s


def md_cell(v) -> str:
    """Markdown 表格单元格：转义 `|`、压一行。"""
    if v is None or v == '':
        return ''
    return str(v).replace('|', '\\|').replace('\n', ' ').replace('\r', ' ').strip()


def write_md_table(path: Path, header: list[str], rows: list[list]):
    """写一张 GitHub-flavored Markdown 表格。"""
    with path.open('w', encoding='utf-8') as f:
        f.write('| ' + ' | '.join(header) + ' |\n')
        f.write('|' + '|'.join(['---'] * len(header)) + '|\n')
        for r in rows:
            f.write('| ' + ' | '.join(md_cell(c) for c in r) + ' |\n')


def write_dsv(path: Path, header: list[str], rows: list[list], delim: str = DELIM):
    with path.open('w', encoding='utf-8') as f:
        f.write(delim.join(header) + '\n')
        for r in rows:
            f.write(delim.join(clean(c, delim) for c in r) + '\n')


INTERFACE_RULES = [
    ('Illumination', ('light', 'led', 'illumination', 'lamp')),
    ('Valve',        ('valve', 'motor')),
    ('Heater',       ('heater',)),
    ('Door Sensor',  ('door', 'switch', 'sensor')),
    ('Ozonizer',     ('ozonizer',)),
    ('Fan',          ('fan',)),
]


def classify_interface(connected_device, interface_name) -> str:
    text = f"{connected_device or ''} {interface_name or ''}".lower()
    for label, keywords in INTERFACE_RULES:
        if any(k in text for k in keywords):
            return label
    return 'Other'


def make_device_type(connected_device, interface_name) -> str:
    """把器件名 + interface 中的电气参数合成 Device Type 列。"""
    name = (connected_device or '').strip()
    spec = ''
    src = interface_name or ''
    m = re.search(r'\(([^)]+)\)', src)
    if m and re.search(r'\d', m.group(1)):
        spec = m.group(1).strip()
    else:
        m2 = re.findall(r'\d+(?:\.\d+)?\s?(?:V|mA|A|W|w|Hz)', src)
        if m2:
            spec = '/'.join(m2)
    return f"{name}({spec})" if spec else name


def normalize_record(record: dict) -> dict:
    """读取 l2_tester.runner 写出的单条记录。

    runner 输出形如：
      {image, image_path, prompt_version, overall_success, elapsed,
       api_error, validation_error, parsed_data, raw}
    parsed_data.interfaces[i] 含 ecu_type / interface / connected_device / connector / index
    """
    return {
        'image': record.get('image'),
        'success': record.get('overall_success'),
        'elapsed': record.get('elapsed'),
        'error': record.get('validation_error') or record.get('api_error'),
        'parsed': record.get('parsed_data'),
    }


def convert(records: list[dict], tag: str = '') -> dict[str, Path]:
    summary_rows = []
    conn_rows = []
    l2_table_rows = []
    l2_md_rows = []

    for raw in records:
        r = normalize_record(raw)
        img = r['image']

        # summary 行
        conn_total = 0
        if r['parsed']:
            conn_total = len(r['parsed'].get('interfaces', []) or [])
        summary_rows.append([
            img,
            'L2',
            r['success'],
            f"{r['elapsed']:.2f}" if isinstance(r['elapsed'], (int, float)) else '',
            conn_total,
            r['error'],
        ])

        # interfaces 明细行
        if not r['parsed']:
            continue
        for c in r['parsed'].get('interfaces', []) or []:
            ecu = c.get('ecu_type')
            iface = c.get('interface')
            # v2 用 device_type,v1 用 connected_device。优先 v2 字段;DSV 列名不变。
            dev = c.get('device_type') if 'device_type' in c else c.get('connected_device')
            connector = c.get('connector')
            index = c.get('index')

            conn_rows.append([img, ecu, iface, dev, connector, index])
            l2_table_rows.append([ecu, iface, dev, connector, index])
            l2_md_rows.append([
                ecu,
                classify_interface(dev, iface),
                make_device_type(dev, iface),
                connector,
                index,
            ])

    suffix = f"_{tag}" if tag else ''
    out = {
        'summary':        RESULT_DIR / f"summary{suffix}.dsv",
        'l2_connections': RESULT_DIR / f"l2_connections{suffix}.dsv",
        'l2_table':       RESULT_DIR / f"l2_table{suffix}.dsv",
        'l2_md':          RESULT_DIR / f"l2_table{suffix}.md",
    }

    write_dsv(out['summary'],
              ['image', 'level', 'success', 'elapsed_sec', 'count', 'error'],
              summary_rows)
    write_dsv(out['l2_connections'],
              ['image', 'ecu_type', 'interface', 'connected_device', 'connector', 'index'],
              conn_rows)
    write_dsv(out['l2_table'],
              ['ECU type', 'Interface', '连接的器件', 'Connector', 'Index'],
              l2_table_rows, delim=TABLE_DELIM)
    write_md_table(out['l2_md'],
                   ['ECU Type', 'Interface', 'Device Type', 'Connector', 'Index'],
                   l2_md_rows)
    return out


if __name__ == '__main__':
    if len(sys.argv) < 2:
        print('用法: python analysis/json_to_dsv.py <input.json> [<input2.json> ...]', file=sys.stderr)
        sys.exit(1)

    records = []
    for arg in sys.argv[1:]:
        data = json.loads(Path(arg).read_text(encoding='utf-8'))
        if isinstance(data, list):
            records.extend(data)
        else:
            records.append(data)

    tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    paths = convert(records, tag=tag)
    print('已生成:')
    for k, p in paths.items():
        rows = sum(1 for _ in p.open()) - 1
        print(f'  {k:18s} {p}  ({rows} 行数据)')
