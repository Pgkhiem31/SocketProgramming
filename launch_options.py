"""Tham số khởi chạy dùng chung cho CLI và GUI."""

import argparse
from ipaddress import IPv4Address
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MIB = 1024 * 1024


def port(value):
    number = int(value)
    if not 1 <= number <= 65535:
        raise argparse.ArgumentTypeError("Cổng phải nằm trong khoảng 1–65535.")
    return number


def target(value):
    address, separator, number = value.partition(":")
    if not separator:
        raise argparse.ArgumentTypeError("Nhập đích discovery theo dạng IPv4:CỔNG.")
    return str(IPv4Address(address)), port(number)


def display_name(value):
    name = value.strip()
    if "|" in name:
        raise argparse.ArgumentTypeError("Tên hiển thị không được chứa ký tự '|'.")
    if not name or len(name) > 40 or not name.isprintable():
        raise argparse.ArgumentTypeError("Tên hiển thị phải có 1–40 ký tự hiển thị được.")
    return name


def limit(value):
    number = int(value)
    if not 1 <= number <= 4096:
        raise argparse.ArgumentTypeError("Giới hạn tệp phải nằm trong khoảng 1–4096 MiB.")
    return number


def launch_options(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("--name", type=display_name, help="Tên hiển thị")
    parser.add_argument("--tcp-port", type=port, help="Cổng TCP, mặc định 5000")
    parser.add_argument("--udp-port", type=port, help="Cổng UDP, mặc định 9999")
    parser.add_argument("--interface", type=IPv4Address, help="IPv4 của card mạng")
    parser.add_argument("--broadcast", type=IPv4Address, help="Địa chỉ broadcast IPv4")
    parser.add_argument("--data-dir", type=Path, help="Thư mục dữ liệu của phiên LANLink")
    parser.add_argument("--downloads", type=Path, help="Thư mục nhận tệp")
    parser.add_argument("--file-limit-mib", type=limit, help="Kích thước tối đa mỗi tệp, mặc định 512 MiB")
    parser.add_argument("--discovery-target", type=target, action="append", default=[],
                        help="Đích UDP IPv4:CỔNG để kiểm thử nhiều phiên")
    return parser.parse_args()
