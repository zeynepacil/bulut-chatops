"""Giriş noktası: `python -m chatops`"""
from __future__ import annotations

import logging

from .audit import AuditLogger
from .cloud.aws_ec2 import AwsEc2Provider
from .config import load_settings
from .rbac import RBAC
from .service import ChatOpsService


def main() -> None:
    try:  # yerel geliştirmede .env dosyası varsa yükle
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        pass

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()

    service = ChatOpsService(
        provider=AwsEc2Provider(settings.aws_region, settings.managed_tag_key, settings.managed_tag_value),
        rbac=RBAC.from_file(settings.rbac_file),
        audit=AuditLogger(settings.audit_file),
    )

    from .discord_bot import ChatOpsBot

    ChatOpsBot(service, settings).run(settings.discord_token, log_handler=None)


if __name__ == "__main__":
    main()
