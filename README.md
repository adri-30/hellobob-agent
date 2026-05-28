# hellobob-agent

Worker LiveKit Agents (Python) pour HelloBob. Un seul worker multi-tenant :
- **Web test** : rooms `web-test-*` → config chargée via `org_id` (room metadata).
- **Appel SIP entrant** (Telnyx → LiveKit) : config chargée via le numéro composé (DNIS).

La config est fetchée auprès de l'app HelloBob :
`GET https://hellobob.pro/api/public/agent/config?dnis=…` ou `?org_id=…`,
signée HMAC-SHA256 avec `WORKER_SHARED_SECRET`.

---

## Structure

```
hellobob-agent/
├── agent.py            # entrypoint LiveKit Agents
├── config_client.py    # client HTTP signé HMAC vers hellobob.pro
├── requirements.txt
├── Dockerfile
├── .env.example
├── .gitignore
└── README.md
```

---

## Développement local

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # remplis les valeurs
python agent.py dev    # mode dev : prend tous les jobs
```

Teste un appel depuis le bouton **"Tester l'assistant (web)"** du dashboard
HelloBob — le worker doit accepter le job et tu dois entendre le greeting.

---

## Déploiement LiveKit Cloud Agents

Installe la CLI puis :

```bash
# 1. Auth
lk cloud auth

# 2. Crée l'agent (la 1ère fois seulement)
lk agent create \
  --name hellobob \
  --subdomain <ton-projet>

# 3. Définis les secrets (à refaire si tu les changes)
lk agent update-secrets \
  --secrets-file .env

# 4. Déploie le code
lk agent deploy
```

Vérifie dans le dashboard LiveKit Cloud → **Agents** : `hellobob` doit être
`Running`. Les logs apparaissent en temps réel.

### Variables d'environnement requises

| Var | Source |
|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | LiveKit Cloud → Settings → Keys |
| `LIVEKIT_AGENT_NAME` | `hellobob` (doit matcher `mintWebTestToken` côté app) |
| `HELLOBOB_BASE_URL` | `https://hellobob.pro` (prod) ou URL preview |
| `WORKER_SHARED_SECRET` | **Doit être identique** à celui défini côté app HelloBob |
| `OPENAI_API_KEY` | OpenAI |
| `DEEPGRAM_API_KEY` | Deepgram (STT FR) |
| `CARTESIA_API_KEY` | Cartesia (TTS FR) |
| `CARTESIA_VOICE_ID` | (optionnel) voix par défaut si la config n'en spécifie pas |

---

## Routing — comment l'agent décide quoi faire

```
JobContext arrive
   │
   ├─ room.name commence par "web-test-"  ──► mode WEB
   │     org_id = room.metadata.org_id (ou metadata du 1er participant)
   │     config = GET /api/public/agent/config?org_id=…
   │
   └─ sinon                                ──► mode SIP
         attend le participant SIP
         dnis = sip.trunkPhoneNumber || sip.phoneNumber
         config = GET /api/public/agent/config?dnis=…
```

Côté app, `mintWebTestToken` crée la room avec :
- `metadata = { org_id, mode: "web_test" }`
- `agents = [RoomAgentDispatch(agent_name="hellobob")]`

→ seul le worker `hellobob` est dispatché, et il sait quel tenant servir.

---

## Sécurité — signature HMAC

Chaque requête vers `/api/public/agent/config` envoie :

```
x-hb-timestamp: <unix-seconds>
x-hb-signature: hex(HMAC_SHA256(secret, "${timestamp}.${payload}"))
```

où `payload` = la valeur du paramètre (`dnis` ou `org_id`).
L'app rejette les requêtes dont le timestamp dérive de plus de 5 minutes.

---

## Premier push

```bash
git init
git add .
git commit -m "init hellobob-agent"
git branch -M main
git remote add origin git@github.com:<you>/hellobob-agent.git
git push -u origin main
```
