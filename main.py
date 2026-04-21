from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from fastapi.responses import FileResponse, StreamingResponse
import jwt
from datetime import datetime, timedelta
from fastapi.security import OAuth2PasswordBearer
import os
import pandas as pd
import io
import re

# --- SECURITY CONFIG ---
SECRET_KEY = "gmc_super_secret_shield_2026"
ALGORITHM = "HS256"
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="login")

# Pattern: GMC followed by 8 digits date, then a dash and ID numbers
# Example: GMC-20260420-101
ID_PATTERN = r"^GMC-(\d{8})-\d+$"

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- IN-MEMORY DATABASE ---
active_patients = {} 
daily_traffic_count = 0
entry_logs = []

class LoginRequest(BaseModel):
    pin: str

class ScanRequest(BaseModel):
    patient_id: str
    is_trauma: bool = False

# --- HELPER FUNCTIONS ---
def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.utcnow() + timedelta(hours=12)
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)

async def get_current_user(token: str = Depends(oauth2_scheme)):
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except:
        raise HTTPException(status_code=401, detail="Invalid token")

# --- ROUTES ---

@app.get("/")
async def read_index():
    return FileResponse('index.html')

@app.post("/login")
async def login(data: LoginRequest):
    if data.pin == "1122":
        token = create_access_token(data={"sub": "guard", "role": "guard"})
        return {"access_token": token, "token_type": "bearer"}
    elif data.pin == "9999":
        token = create_access_token(data={"sub": "admin", "role": "admin"})
        return {"access_token": token, "token_type": "bearer"}
    raise HTTPException(status_code=401, detail="Invalid PIN")

@app.get("/api/stats")
async def get_stats(user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403, detail="Unauthorized")
    
    total_inside = sum(p["attendants_inside"] for p in active_patients.values())
    return {
        "total_inside": total_inside,
        "daily_traffic": daily_traffic_count,
        "capacity_percentage": round((total_inside / 50) * 100, 1)
    }

@app.post("/scan-pro")
async def verify_entry_pro(data: ScanRequest, user: dict = Depends(get_current_user)):
    global daily_traffic_count, entry_logs
    if user.get("role") != "guard":
        raise HTTPException(status_code=403, detail="Only guards can scan")
    
    p_id = data.patient_id.upper().strip()
    today_str = datetime.now().strftime("%Y%m%d")

    # 1. SECURITY: Pattern Match (Check if it's our hospital's QR)
    match = re.match(ID_PATTERN, p_id)
    if not match:
        return {"screen_color": "RED", "message": "INVALID QR FORMAT", "icon": "🚫"}

    # 2. SECURITY: Date Check (Check if it's today's slip)
    extracted_date = match.group(1)
    if extracted_date != today_str:
        return {"screen_color": "RED", "message": "EXPIRED: OLD SLIP", "icon": "⏰"}

    # 3. LOGIC: Registration & Capacity
    if p_id not in active_patients:
        active_patients[p_id] = {"attendants_inside": 0}

    p = active_patients[p_id]
    dynamic_limit = 2 if data.is_trauma else 1
    
    if p["attendants_inside"] < dynamic_limit:
        p["attendants_inside"] += 1
        daily_traffic_count += 1
        entry_logs.append({
            "Patient ID": p_id,
            "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Trauma": "YES" if data.is_trauma else "NO",
            "Action": "ENTRY"
        })
        return {"screen_color": "GREEN", "message": "ENTRY ALLOWED", "icon": "✔️"}
    
    return {"screen_color": "RED", "message": "LIMIT FULL", "icon": "🛑"}

@app.get("/exit/{patient_id}")
async def verify_exit(patient_id: str, user: dict = Depends(get_current_user)):
    if user.get("role") != "guard":
        raise HTTPException(status_code=403)
    
    p_id = patient_id.upper().strip()
    if p_id in active_patients and active_patients[p_id]["attendants_inside"] > 0:
        active_patients[p_id]["attendants_inside"] -= 1
        entry_logs.append({
            "Patient ID": p_id,
            "Timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "Action": "EXIT"
        })
        return {"screen_color": "BLUE", "message": "EXIT RECORDED", "icon": "📤"}
    
    return {"screen_color": "RED", "message": "INVALID EXIT", "icon": "❌"}

@app.get("/api/export")
async def export_logs(user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        raise HTTPException(status_code=403)
    
    df = pd.DataFrame(entry_logs) if entry_logs else pd.DataFrame([{"Message": "No logs recorded"}])
    stream = io.StringIO()
    df.to_csv(stream, index=False)
    
    return StreamingResponse(
        iter([stream.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=ER_Report_{datetime.now().strftime('%Y%m%d')}.csv"}
    )