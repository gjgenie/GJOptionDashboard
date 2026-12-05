import csv
from datetime import datetime
from timestamp_utils import parse_date


def parse_expiry(value):
    try:
        return parse_date(value)
    except ValueError:
        return datetime.strptime(value.upper(), '%d%b%Y').date()


def resolve(day, config):
    c = config['expiry']
    mode = c['mode'].upper()
    if mode == 'MANUAL':
        exp = parse_expiry(c['manual_expiry'])
        if exp < day or (exp == day and not c['allow_expiry_day']):
            raise ValueError(f'Expiry {exp} is invalid for {day}')
        return exp
    if mode not in ('NEAREST', 'NEXT', 'MONTHLY'):
        raise ValueError(f'Unknown expiry mode {mode}')
    # Contract metadata must identify listing date as well as expiry; do not infer rules.
    with open(c['contracts_file'], newline='') as f:
        contracts = list(csv.DictReader(f))
    candidates = []
    for row in contracts:
        exp, listed = parse_date(row['expiry']), parse_date(row['listed_from'])
        if listed <= day and (exp > day or (exp == day and c['allow_expiry_day'])):
            if mode != 'MONTHLY' or row['monthly'].lower() in ('true', '1', 'yes'):
                candidates.append(exp)
    candidates = sorted(set(candidates))
    index = 1 if mode == 'NEXT' else 0
    if len(candidates) <= index:
        raise ValueError(f'No verified {mode} contract for {day}')
    return candidates[index]
