# main.py (Combined Code Analysis Backend)
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import google.generativeai as genai
import os
import json
import re
import uuid
from datetime import datetime, timedelta
from collections import defaultdict
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Code Complexity Analyzer API",
    description="Analyze code complexity using Gemini AI",
    version="1.0.0"
)

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Rate limiting
RATE_LIMIT_MS = 3000
last_analysis_at = 0

# Pydantic models
class CodeAnalysisRequest(BaseModel):
    code: str
    language: str

class AnalysisResult(BaseModel):
    linesOfCode: int
    timeComplexity: str
    spaceComplexity: str
    explanation: str

class AnalysisHistoryItem(BaseModel):
    id: str
    code: str
    language: str
    linesOfCode: int
    timeComplexity: str
    spaceComplexity: str
    explanation: str
    timestamp: str

# In-memory storage (in production, use a database)
analysis_storage = []

# Setup Gemini API
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")

def setup_gemini():
    """Initialize Gemini AI"""
    if not GEMINI_API_KEY:
        logger.warning("No GEMINI_API_KEY found in environment variables")
        return None
    
    try:
        genai.configure(api_key=GEMINI_API_KEY)
        logger.info("Gemini API configured successfully")
        
        # Try available models
        model_priority = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash-lite"]
        for model_name in model_priority:
            try:
                model = genai.GenerativeModel(model_name)
                # Test connection
                response = model.generate_content("Hello")
                if getattr(response, "text", None):
                    logger.info(f"Successfully connected to {model_name}")
                    return model
            except Exception as e:
                logger.warning(f"Failed to connect to {model_name}: {e}")
                continue
        
        return None
    except Exception as e:
        logger.error(f"Gemini configuration failed: {e}")
        return None

gemini_model = setup_gemini()
GEMINI_AVAILABLE = gemini_model is not None
logger.info(f"Gemini available: {GEMINI_AVAILABLE}")

def count_lines_of_code(code: str) -> int:
    """Count non-empty, non-comment lines of code"""
    lines = code.split("\n")
    count = 0
    
    for line in lines:
        trimmed = line.strip()
        if trimmed:
            # Skip single-line comments for common languages
            if trimmed.startswith("//") or trimmed.startswith("#") or trimmed.startswith("--"):
                continue
            # Skip multi-line comment starts
            if trimmed.startswith("/*") or trimmed.startswith("<!--"):
                continue
            # Skip import/package statements for more accurate count
            if trimmed.startswith("import ") or trimmed.startswith("from ") or trimmed.startswith("package "):
                continue
            count += 1
    
    return count

def find_existing_analysis(code: str) -> Optional[Dict]:
    """Find existing analysis in storage"""
    for item in analysis_storage:
        if item.get("code") == code:
            return item
    return None

async def analyze_with_gemini(code: str, language: str) -> Dict[str, Any]:
    """Analyze code complexity using Gemini AI"""
    try:
        prompt = f"""
        Analyze the following {language} code and ONLY return JSON in this exact format:
        
        {{
          "timeComplexity": "O(...)",
          "spaceComplexity": "O(...)",
          "explanation": "..."
        }}
        
        Code:
        ```{language}
        {code}
        ```
        
        Important:
        1. timeComplexity must be in Big O notation (e.g., O(n), O(n²), O(log n), O(1))
        2. spaceComplexity must be in Big O notation
        3. explanation should be 2-3 sentences explaining the complexity analysis
        4. Return ONLY the JSON, no other text
        """
        
        response = gemini_model.generate_content(prompt)
        response_text = getattr(response, "text", str(response))
        
        # Clean the response
        response_text = response_text.strip()
        response_text = re.sub(r'^```json\s*', '', response_text)
        response_text = re.sub(r'^```\s*', '', response_text)
        response_text = re.sub(r'\s*```$', '', response_text)
        
        try:
            parsed = json.loads(response_text)
        except json.JSONDecodeError:
            # Try to extract JSON if it's embedded in text
            json_match = re.search(r'\{.*\}', response_text, re.DOTALL)
            if json_match:
                parsed = json.loads(json_match.group())
            else:
                parsed = {}
        
        # Validate and set defaults
        time_complexity = parsed.get("timeComplexity", "O(?)")
        space_complexity = parsed.get("spaceComplexity", "O(?)")
        explanation = parsed.get("explanation", "AI could not analyze this code.")
        
        # Clean up complexity notations
        time_complexity = re.sub(r'[^O()n²log0-9+\-*/^ ]', '', time_complexity)
        space_complexity = re.sub(r'[^O()n²log0-9+\-*/^ ]', '', space_complexity)
        
        return {
            "timeComplexity": time_complexity if time_complexity.startswith("O(") else f"O({time_complexity})",
            "spaceComplexity": space_complexity if space_complexity.startswith("O(") else f"O({space_complexity})",
            "explanation": explanation[:500]  # Limit explanation length
        }
        
    except Exception as e:
        logger.error(f"Gemini analysis failed: {e}")
        raise Exception(f"AI analysis failed: {str(e)}")

def get_fallback_analysis(code: str, language: str) -> Dict[str, Any]:
    """Fallback analysis when Gemini is not available"""
    lines = count_lines_of_code(code)
    
    # Simple heuristic-based analysis
    if lines < 10:
        return {
            "timeComplexity": "O(1)",
            "spaceComplexity": "O(1)",
            "explanation": "Small code snippet with constant time and space complexity."
        }
    elif "for" in code or "while" in code:
        if "for" in code and code.count("for") > 1:
            return {
                "timeComplexity": "O(n²)",
                "spaceComplexity": "O(1)",
                "explanation": "Contains nested loops indicating quadratic time complexity with constant space usage."
            }
        else:
            return {
                "timeComplexity": "O(n)",
                "spaceComplexity": "O(1)",
                "explanation": "Contains linear iteration through data with constant space complexity."
            }
    elif "recursive" in code or "def " in code and "def " in code[code.find("def ") + 4:]:
        return {
            "timeComplexity": "O(log n)",
            "spaceComplexity": "O(log n)",
            "explanation": "Recursive function detected with logarithmic complexity."
        }
    else:
        return {
            "timeComplexity": "O(n)",
            "spaceComplexity": "O(n)",
            "explanation": "Standard linear complexity for general algorithms."
        }

# ==================== API ENDPOINTS ====================

@app.get("/")
async def root():
    return {
        "message": "Code Complexity Analyzer API",
        "status": "active",
        "version": "1.0.0",
        "gemini_available": GEMINI_AVAILABLE,
        "endpoints": {
            "POST /api/analyze": "Analyze code complexity",
            "GET /api/analyses": "Get recent analyses",
            "GET /api/health": "Health check"
        }
    }

@app.get("/api/health")
async def health_check():
    return {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "gemini_available": GEMINI_AVAILABLE,
        "rate_limit_ms": RATE_LIMIT_MS,
        "stored_analyses": len(analysis_storage)
    }

@app.post("/api/analyze", response_model=AnalysisResult)
async def analyze_code(request: CodeAnalysisRequest):
    """
    Analyze code complexity - compatible with original routes.ts endpoint
    """
    global last_analysis_at
    
    try:
        # Rate limiting
        now = datetime.now().timestamp() * 1000
        if now - last_analysis_at < RATE_LIMIT_MS:
            raise HTTPException(status_code=429, detail="Slow down 😅 Wait a few seconds.")
        last_analysis_at = now
        
        # Validate input
        if not request.code or len(request.code.strip()) == 0:
            raise HTTPException(status_code=400, detail="Code is required")
        
        if not request.language:
            raise HTTPException(status_code=400, detail="Language is required")
        
        # Check API key
        if not GEMINI_API_KEY:
            raise HTTPException(status_code=400, detail="Gemini API key missing ⚠️")
        
        # Check for existing analysis
        existing = find_existing_analysis(request.code)
        if existing:
            return AnalysisResult(
                linesOfCode=existing["linesOfCode"],
                timeComplexity=existing["timeComplexity"],
                spaceComplexity=existing["spaceComplexity"],
                explanation=existing["explanation"]
            )
        
        # Calculate lines of code
        lines_of_code = count_lines_of_code(request.code)
        
        # Perform analysis
        if GEMINI_AVAILABLE:
            try:
                analysis = await analyze_with_gemini(request.code, request.language)
            except Exception as e:
                logger.warning(f"Gemini failed, using fallback: {e}")
                analysis = get_fallback_analysis(request.code, request.language)
        else:
            analysis = get_fallback_analysis(request.code, request.language)
        
        # Create result
        result = AnalysisResult(
            linesOfCode=lines_of_code,
            timeComplexity=analysis["timeComplexity"],
            spaceComplexity=analysis["spaceComplexity"],
            explanation=analysis["explanation"]
        )
        
        # Store in history
        history_item = {
            "id": str(uuid.uuid4()),
            "code": request.code,
            "language": request.language,
            "linesOfCode": lines_of_code,
            "timeComplexity": analysis["timeComplexity"],
            "spaceComplexity": analysis["spaceComplexity"],
            "explanation": analysis["explanation"],
            "timestamp": datetime.now().isoformat()
        }
        
        analysis_storage.append(history_item)
        
        # Limit storage size
        if len(analysis_storage) > 1000:
            analysis_storage.pop(0)
        
        logger.info(f"Analysis complete: {lines_of_code} lines, {analysis['timeComplexity']} time, {analysis['spaceComplexity']} space")
        return result
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Analysis error: {e}")
        raise HTTPException(status_code=500, detail="Server crashed analyzing code 😭")

@app.get("/api/analyses")
async def get_recent_analyses(limit: int = 10):
    """
    Get recent analyses - compatible with original routes.ts endpoint
    """
    try:
        recent = analysis_storage[-limit:] if analysis_storage else []
        
        # Convert to response format
        response = []
        for item in reversed(recent):  # Return newest first
            response.append({
                "id": item["id"],
                "code": item["code"][:100] + "..." if len(item["code"]) > 100 else item["code"],
                "language": item["language"],
                "linesOfCode": item["linesOfCode"],
                "timeComplexity": item["timeComplexity"],
                "spaceComplexity": item["spaceComplexity"],
                "explanation": item["explanation"],
                "timestamp": item["timestamp"]
            })
        
        return response
        
    except Exception as e:
        logger.error(f"Failed fetching history: {e}")
        raise HTTPException(status_code=500, detail="Failed fetching history")

@app.get("/api/analytics")
async def get_analytics():
    """Get analytics about analyses"""
    try:
        if not analysis_storage:
            return {
                "total": 0,
                "by_language": {},
                "avg_complexity": {"time": "O(1)", "space": "O(1)"}
            }
        
        # Count by language
        language_counts = defaultdict(int)
        time_complexities = []
        space_complexities = []
        
        for item in analysis_storage:
            language_counts[item["language"]] += 1
            time_complexities.append(item["timeComplexity"])
            space_complexities.append(item["spaceComplexity"])
        
        # Find most common complexity
        def most_common_complexity(complexities):
            if not complexities:
                return "O(1)"
            from collections import Counter
            return Counter(complexities).most_common(1)[0][0]
        
        return {
            "total": len(analysis_storage),
            "by_language": dict(language_counts),
            "avg_complexity": {
                "time": most_common_complexity(time_complexities),
                "space": most_common_complexity(space_complexities)
            },
            "recent_24h": len([item for item in analysis_storage 
                              if datetime.fromisoformat(item["timestamp"].replace('Z', '+00:00')) > 
                              datetime.now() - timedelta(hours=24)])
        }
        
    except Exception as e:
        logger.error(f"Analytics error: {e}")
        return {"error": "Failed to get analytics"}

if __name__ == "__main__":
    import uvicorn
    
    # For Render deployment
    port = int(os.getenv("PORT", 8000))
    
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=port,
        log_level="info"
    )