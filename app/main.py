import os
import logging
import requests
from pydantic import BaseModel
from dotenv import load_dotenv
from app.rag import run_pipeline
from urllib.parse import urlencode
from app.auth import get_current_user
from app.rate_limit import RateLimiter
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import RedirectResponse
from fastapi import FastAPI, Depends, Request, APIRouter
from starlette.middleware.sessions import SessionMiddleware


load_dotenv()

RATELIMITER_LIMIT = int(os.getenv("RATELIMITER_LIMIT", 5))
RATELIMITER_WINDOW_SIZE_IN_SEC = int(os.getenv("RATELIMITER_WINDOW_SIZE_IN_SEC", 60))

limiter = RateLimiter(limit = RATELIMITER_LIMIT, window_seconds = RATELIMITER_WINDOW_SIZE_IN_SEC)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)
logging.getLogger("azure").setLevel(logging.WARNING)

API_URI = os.getenv("AZURE_API_URI")
LOGIN_SCOPE = f"openid profile email {API_URI}/access_as_user"

app = FastAPI()
app.add_middleware(
    SessionMiddleware,
    secret_key=os.getenv("SESSION_SECRET"),
    same_site="lax",
    https_only=False,
)
router = APIRouter(
    prefix="/api/v1"
)
app.include_router(router)

class AskRequest(BaseModel):
    question: str

app.mount("/static", StaticFiles(directory="static"), name="static")

# Local demo (persona picker + authorization toggle). Off unless DEMO_MODE=true.
if os.getenv("DEMO_MODE", "").lower() == "true":
    from app.demo import router as demo_router
    app.include_router(demo_router)
    logger.warning("DEMO_MODE is on: /demo routes are enabled for localhost only")


@app.get("/")
def home():
    return FileResponse("static/index.html")



@app.get("/health")
def health():
    return {
        "status": "ok"
    }


@router.get("/me")
def me(user=Depends(get_current_user)):
    return {
        "name": user.get("name"),
        "groups": user.get("groups", []),
        "scope": user.get("scp"),
    }

@router.post("/ask")
def ask(
    request: AskRequest,
    user=Depends(get_current_user)
):
    # Groups come from the validated token. Authorization is always on here.
    result = run_pipeline(request.question, user.get("groups", []), apply_authz=True)

    return {
        "question": request.question,
        "answer": result["answer"],
        "sources": result["sources"],
    }

@app.get("/login")
def login():
    tenant_id = os.getenv("AZURE_TENANT_ID")
    client_id = os.getenv("AZURE_CLIENT_APP_ID")
    redirect_uri = os.getenv("AZURE_REDIRECT_URI")

    params = {
        "client_id": client_id,
        "response_type": "code",
        "redirect_uri": redirect_uri,
        "response_mode": "query",
        "scope": LOGIN_SCOPE,
    }

    url = (
        f"https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/authorize?"
        + urlencode(params)
    )

    print(url)
    print(RedirectResponse(url))

    return RedirectResponse(url)

@app.get("/auth/callback")
def auth_callback(request: Request, code: str):
    tenant_id = os.getenv("AZURE_TENANT_ID")
    client_id = os.getenv("AZURE_CLIENT_APP_ID")
    client_secret = os.getenv("AZURE_CLIENT_SECRET")
    redirect_uri = os.getenv("AZURE_REDIRECT_URI")

    token_url = (
        f"https://login.microsoftonline.com/"
        f"{tenant_id}/oauth2/v2.0/token"
    )

    data = {
        "client_id": client_id,
        "client_secret": client_secret,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri,
        "scope": LOGIN_SCOPE,
    }

    response = requests.post(token_url, data=data)

    print(response)

    if response.status_code != 200:
        return {
            "error": "Token exchange failed",
            "details": response.json(),
        }

    tokens = response.json()
    print(tokens)

    access_token = tokens.get("access_token")
    print(access_token)

    if not access_token:
        return {
            "error": "No access token received"
        }

    request.session["access_token"] = access_token

    # Signed in: send the user back to the app
    return RedirectResponse("/")
