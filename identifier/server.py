from fastapi import FastAPI, APIRouter, File, UploadFile, HTTPException, Form
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional
import uuid
from datetime import datetime
import re
import docx
import PyPDF2
import io
from fastapi.responses import JSONResponse

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI()

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# Define Models
class StatusCheck(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    client_name: str
    timestamp: datetime = Field(default_factory=datetime.utcnow)

class StatusCheckCreate(BaseModel):
    client_name: str

class DNASequenceMatch(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    sequence: str
    position: int
    context_before: str
    context_after: str
    match_length: int

class SearchResult(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    filename: str
    search_sequence: str
    total_matches: int
    matches: List[DNASequenceMatch]
    timestamp: datetime = Field(default_factory=datetime.utcnow)

# Document parsing functions
def extract_text_from_docx(file_content: bytes) -> str:
    """Extract text from Word document"""
    try:
        doc = docx.Document(io.BytesIO(file_content))
        text = []
        for paragraph in doc.paragraphs:
            text.append(paragraph.text)
        return '\
'.join(text)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error reading Word document: {str(e)}")

def extract_text_from_pdf(file_content: bytes) -> str:
    """Extract text from PDF document"""
    try:
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(file_content))
        text = []
        for page in pdf_reader.pages:
            text.append(page.extract_text())
        return '\
'.join(text)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error reading PDF document: {str(e)}")

def normalize_dna_sequence(sequence: str) -> str:
    """Normalize DNA sequence by removing spaces, newlines and converting to uppercase"""
    return re.sub(r'[^ATCG]', '', sequence.upper())

def find_dna_sequences(text: str, target_sequence: str, context_length: int = 50) -> List[DNASequenceMatch]:
    """Find all occurrences of DNA sequence in text with context"""
    matches = []
    normalized_text = normalize_dna_sequence(text)
    normalized_target = normalize_dna_sequence(target_sequence)
    
    if not normalized_target:
        return matches
    
    # Find all matches using regex
    for match in re.finditer(re.escape(normalized_target), normalized_text, re.IGNORECASE):
        start = match.start()
        end = match.end()
        
        # Get context before and after
        context_start = max(0, start - context_length)
        context_end = min(len(normalized_text), end + context_length)
        
        context_before = normalized_text[context_start:start]
        context_after = normalized_text[end:context_end]
        
        match_obj = DNASequenceMatch(
            sequence=match.group(),
            position=start,
            context_before=context_before,
            context_after=context_after,
            match_length=len(match.group())
        )
        matches.append(match_obj)
    
    return matches

# Routes
@api_router.get("/")
async def root():
    return {"message": "DNA Sequence Identifier API"}

@api_router.post("/upload-and-search", response_model=SearchResult)
async def upload_and_search(
    file: UploadFile = File(...),
    sequence: str = Form(...)
):
    """Upload a document and search for DNA sequence"""
    
    # Validate file type
    allowed_types = [
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",  # .docx
        "application/msword",  # .doc
        "application/pdf"
    ]
    
    if file.content_type not in allowed_types:
        raise HTTPException(
            status_code=400, 
            detail="Only Word documents (.docx, .doc) and PDF files are supported"
        )
    
    try:
        # Read file content
        file_content = await file.read()
        
        # Extract text based on file type
        if file.content_type == "application/pdf":
            document_text = extract_text_from_pdf(file_content)
        else:
            document_text = extract_text_from_docx(file_content)
        
        # Search for DNA sequences
        matches = find_dna_sequences(document_text, sequence)
        
        # Create search result
        result = SearchResult(
            filename=file.filename,
            search_sequence=normalize_dna_sequence(sequence),
            total_matches=len(matches),
            matches=matches
        )
        
        # Store result in database
        result_dict = result.dict()
        await db.search_results.insert_one(result_dict)
        
        return result
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error processing file: {str(e)}")

@api_router.get("/search-history", response_model=List[SearchResult])
async def get_search_history(limit: int = 10):
    """Get recent search history"""
    try:
        results = await db.search_results.find().sort("timestamp", -1).limit(limit).to_list(limit)
        return [SearchResult(**result) for result in results]
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Error retrieving search history: {str(e)}")

@api_router.post("/status", response_model=StatusCheck)
async def create_status_check(input: StatusCheckCreate):
    status_dict = input.dict()
    status_obj = StatusCheck(**status_dict)
    _ = await db.status_checks.insert_one(status_obj.dict())
    return status_obj

@api_router.get("/status", response_model=List[StatusCheck])
async def get_status_checks():
    status_checks = await db.status_checks.find().to_list(1000)
    return [StatusCheck(**status_check) for status_check in status_checks]

# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()