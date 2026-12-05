"""Collect the user-requested three-day ATM verification sample, with resumable CSVs."""
import argparse
from datetime import date
import yaml
from historical_collector import collect, planned
from opstra_client import Client, StopCollection


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--max-requests', type=int, default=20)
    args = parser.parse_args()
    if args.max_requests < 1 or args.max_requests > 1125:
        parser.error('max-requests must be between 1 and 1125')
    with open('config.yaml') as f:
        config = yaml.safe_load(f)
    config['provider']['authorized_access_verified'] = True
    config['provider']['collection_enabled'] = True
    config['market']['calendar_file'] = 'calendar_december_verification.csv'
    config['expiry'].update(mode='MANUAL', manual_expiry='2026-12-08')
    config['api']['max_requests_per_run'] = args.max_requests
    config['api']['request_interval_seconds'] = 1  # User reports no provider limits; requests remain sequential.
    # This is a limited sample for the user to verify; do not set one_minute_verified.
    plan = planned(config, date(2026, 12, 2), date(2026, 12, 4))
    collect(config, Client(config), plan)

if __name__ == '__main__':
    try:
        main()
    except (StopCollection, ValueError, OSError) as e:
        raise SystemExit(str(e))
