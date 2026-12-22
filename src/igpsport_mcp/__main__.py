"""python -m igpsport_mcp [servir|connexion|etat|oublier|controle]"""

import getpass
import json
import os
import sys

from . import client as api
from . import config as reglages
from . import controle as verification
from .session import ApiError, Gestionnaire


def main(arguments=None):
    arguments = sys.argv[1:] if arguments is None else arguments
    commande = arguments[0] if arguments else "servir"
    config = reglages.depuis_environnement()
    gestionnaire = Gestionnaire(config)
    client = api.Client(gestionnaire)
    controle = verification.Controle(config, client)

    if commande == "connexion":
        email = input("E-mail iGPSPORT : ").strip()
        mot_de_passe = getpass.getpass("Mot de passe (saisie invisible) : ")
        try:
            gestionnaire.enregistrer(email, mot_de_passe)
        except ApiError as exc:
            print(f"Échec : {exc}")
            return 1
        print("Connexion réussie. Identifiants chiffrés enregistrés.")
    elif commande == "oublier":
        gestionnaire.oublier()
        print("Identifiants effacés.")
    elif commande == "etat":
        print(json.dumps(gestionnaire.etat(), ensure_ascii=False, indent=2))
    elif commande == "controle":
        bilan = controle.executer()
        print(json.dumps(bilan, ensure_ascii=False, indent=2))
        return 0 if bilan["ok"] else 1
    elif commande == "servir":
        import uvicorn

        from .web import creer_application

        controle.demarrer()
        uvicorn.run(creer_application(config, gestionnaire, client, controle),
                    host=os.environ.get("IGP_HOST", "127.0.0.1"),
                    port=int(os.environ.get("IGP_PORT", "8000")),
                    access_log=False, server_header=False)  # les liens de fichiers restent hors des logs
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
