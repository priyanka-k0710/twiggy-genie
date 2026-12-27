from contextlib import asynccontextmanager
from collections import defaultdict, deque
from threading import Lock
import time
from fastapi import FastAPI, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from .store import DomainError
from .mcp_server import mcp, store
from .models import Profile, Signup, Login, SearchFilters, CartChange, PlaceOrder

mcp_app = mcp.streamable_http_app()

@asynccontextmanager
async def lifespan(app):
    async with mcp.session_manager.run():
        yield

app = FastAPI(title="Twiggy Genie Commerce API", version="0.1.0", lifespan=lifespan)
bearer = HTTPBearer(auto_error=False)

# Small demo abuse boundaries. User/session isolation remains in the database.
request_times = defaultdict(deque)
request_lock = Lock()
limits = {"/api/eval/token": 120, "/api/auth/signup": 12, "/api/auth/login": 20}

@app.middleware("http")
async def request_bounds(request: Request, call_next):
    path = request.url.path
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > 1_048_576:
        return JSONResponse(status_code=413, content={"detail":"Request too large"})
    if path in limits and request.method=="POST":
        now = time.monotonic()
        key = (request.client.host if request.client else "unknown", path)
        with request_lock:
            # Bound accumulated state without affecting current valid users.
            if len(request_times)>2000:
                for old in list(request_times):
                    if not request_times[old] or request_times[old][-1]<now-60:
                        del request_times[old]
            history=request_times[key]
            while history and history[0]<now-60:
                history.popleft()
            if len(history)>=limits[path]:
                return JSONResponse(status_code=429, content={"detail":"Too many requests; retry shortly"}, headers={"Retry-After":"60"})
            history.append(now)
    response=await call_next(request)
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["Referrer-Policy"]="no-referrer"
    if path.startswith("/api/"):
        response.headers["Cache-Control"]="no-store"
    return response


@app.exception_handler(DomainError)
async def handle_error(request: Request, exc: DomainError):
    return JSONResponse(status_code=exc.status, content={"detail": str(exc)})

def user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    return store.authenticate(credentials.credentials if credentials else None)

@app.get("/health")
def health():
    return {"status": "ok"}

@app.get("/api/capabilities")
def capabilities():
    import os
    return {"provider_configured":bool(os.getenv("GEMINI_API_KEY")),
            "model":os.getenv("GEMINI_MODEL","gemini-3.5-flash-lite") if os.getenv("GEMINI_API_KEY") else None,
            "simulation":True,"dataset_restaurants":120,"dataset_dishes":3000}

@app.post("/api/eval/token")
def eval_token(profile: Profile):
    return store.new_user(profile)

@app.post("/api/auth/signup", status_code=201)
def signup(body: Signup):
    return store.new_user(body.profile, body.email, body.password)

@app.post("/api/auth/login")
def login(body: Login):
    return store.login(body.email, body.password)

@app.get("/api/profile")
def get_profile(uid=Depends(user)):
    return store.profile(uid)

@app.put("/api/profile")
def put_profile(profile: Profile, uid=Depends(user)):
    return store.update_profile(uid, profile)

@app.post("/api/restaurants/search")
def search(filters: SearchFilters, uid=Depends(user)):
    return store.search(uid, filters)

@app.get("/api/restaurants/{restaurant_id}/menu")
def menu(restaurant_id: str, uid=Depends(user)):
    return store.menu(uid, restaurant_id)

@app.get("/api/cart")
def view_cart(uid=Depends(user)):
    return store.cart(uid)

@app.post("/api/cart")
def add_cart(change: CartChange, uid=Depends(user)):
    return store.change_cart(uid, change)

@app.post("/api/orders/preview")
def preview(uid=Depends(user)):
    return store.preview(uid)

@app.post("/api/orders")
def place(request: PlaceOrder, uid=Depends(user)):
    return store.place(uid, request)

@app.get("/api/orders/{order_id}")
def track(order_id: str, uid=Depends(user)):
    return store.track(uid, order_id)

@app.get("/api/orders/{order_id}/events")
async def order_events(order_id: str, request: Request, uid=Depends(user)):
    store.track(uid, order_id)  # Validate ownership before starting a stream.
    async def stream():
        previous = None
        for _ in range(60):
            if await request.is_disconnected():
                break
            current = store.track(uid, order_id)
            if current["status"] != previous:
                previous = current["status"]
                yield "data: " + json.dumps({"order_id": order_id, "status": previous}) + "\n\n"
            if previous in ("DELIVERED", "CANCELLED"):
                break
            await asyncio.sleep(2)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control":"no-cache", "X-Accel-Buffering":"no"})

@app.post("/api/orders/{order_id}/cancel")
def cancel(order_id: str, uid=Depends(user)):
    return store.cancel(uid, order_id)

from .agent import ChatInput, handle_turn
import asyncio
import json

@app.post("/api/chat")
async def chat(body: ChatInput, credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    uid = store.authenticate(credentials.credentials if credentials else None)
    token = credentials.credentials
    async def events():
        queue = asyncio.Queue()
        async def emit(event):
            await queue.put(event)
        async def run():
            try:
                result = await handle_turn(uid, token, body.message, emit)
                for word in result["reply"].split(" "):
                    await emit({"type": "delta", "text": word+" "})
                    await asyncio.sleep(0.008)
                await emit({"type": "done", **result})
            except Exception:
                await emit({"type": "error", "message": "Genie could not complete this request. Please try again."})
            finally:
                await queue.put(None)
        task = asyncio.create_task(run())
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield "data: " + json.dumps(event, ensure_ascii=False) + "\n\n"
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    return StreamingResponse(events(), media_type="text/event-stream",
                            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

from pathlib import Path
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
frontend = Path(__file__).resolve().parent.parent / "web" / "dist"
if frontend.exists():
    app.mount("/assets", StaticFiles(directory=frontend/"assets"), name="assets")
    @app.get("/", include_in_schema=False)
    def homepage():
        return FileResponse(frontend/"index.html", headers={"X-Robots-Tag":"noindex, nofollow"})
else:
    @app.get("/", include_in_schema=False)
    def homepage():
        return {"service":"Twiggy Genie","docs":"/docs","mcp":"/mcp","frontend":"Run npm build in web"}

# Route HTTP commerce endpoints first; the MCP app serves the exact /mcp path.
app.mount("/", mcp_app)
