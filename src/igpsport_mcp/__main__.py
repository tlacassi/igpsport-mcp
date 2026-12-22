"""python -m igpsport_mcp [serve|login|status|forget|check]"""

import getpass
import json
import os
import sys

from . import client as api
from . import config as settings
from . import monitor as monitoring
from .session import ApiError, SessionManager


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    command = arguments[0] if arguments else "serve"
    config = settings.from_environment()
    session = SessionManager(config)
    client = api.Client(session)
    monitor = monitoring.Monitor(config, client)

    if command == "login":
        email = input("iGPSPORT e-mail: ").strip()
        password = getpass.getpass("Password (hidden input): ")
        try:
            session.save_credentials(email, password)
        except ApiError as exc:
            print(f"Failed: {exc}")
            return 1
        print("Signed in. Encrypted credentials saved.")
    elif command == "forget":
        session.forget()
        print("Credentials erased.")
    elif command == "status":
        print(json.dumps(session.status(), indent=2))
    elif command == "check":
        report = monitor.run()
        print(json.dumps(report, indent=2))
        return 0 if report["ok"] else 1
    elif command == "serve":
        import uvicorn

        from .web import create_application

        monitor.start()
        uvicorn.run(create_application(config, session, client, monitor),
                    host=os.environ.get("IGP_HOST", "127.0.0.1"),
                    port=int(os.environ.get("IGP_PORT", "8000")),
                    access_log=False, server_header=False)  # keeps file links out of the logs
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
