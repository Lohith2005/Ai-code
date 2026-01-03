// routes.ts (Modified to use Render backend)
import type { Express } from "express";
import { createServer, type Server } from "http";

const RENDER_BACKEND_URL = process.env.RENDER_BACKEND_URL || "http://localhost:8000";
const USE_LOCAL_BACKEND = process.env.USE_LOCAL_BACKEND === "true";
const RATE_LIMIT_MS = 3000;
let lastAnalysisAt = 0;

export async function registerRoutes(app: Express): Promise<Server> {
  // If using local backend, keep original functionality
  if (USE_LOCAL_BACKEND) {
    const apiKey = process.env.GEMINI_API_KEY || process.env.GOOGLE_API_KEY;
    
    app.post("/api/analyze", async (req, res) => {
      try {
        const now = Date.now();
        if (now - lastAnalysisAt < RATE_LIMIT_MS) {
          return res.status(429).json({ message: "Slow down 😅 Wait a few seconds." });
        }
        lastAnalysisAt = now;

        const { code, language } = req.body;
        if (!code || !language) {
          return res.status(400).json({ message: "Code and language are required" });
        }
        
        if (!apiKey) return res.status(400).json({ message: "Gemini API key missing ⚠️" });

        // Forward to Render backend
        try {
          const response = await fetch(`${RENDER_BACKEND_URL}/api/analyze`, {
            method: "POST",
            headers: {
              "Content-Type": "application/json",
            },
            body: JSON.stringify({ code, language })
          });

          if (!response.ok) {
            throw new Error(`Backend responded with ${response.status}`);
          }

          const result = await response.json();
          return res.json(result);
        } catch (error) {
          console.error("Backend request failed:", error);
          return res.status(502).json({ 
            message: "Backend service unavailable",
            error: error.message 
          });
        }

      } catch (err) {
        console.error("🔥 SERVER ERROR:", err);
        res.status(500).json({ message: "Server crashed analyzing code 😭" });
      }
    });

    app.get("/api/analyses", async (_, res) => {
      try {
        // Forward to Render backend
        const response = await fetch(`${RENDER_BACKEND_URL}/api/analyses`);
        
        if (!response.ok) {
          throw new Error(`Backend responded with ${response.status}`);
        }

        const result = await response.json();
        return res.json(result);
      } catch (error) {
        console.error("Backend request failed:", error);
        return res.status(502).json({ 
          message: "Backend service unavailable",
          error: error.message 
        });
      }
    });
  } else {
    // Proxy all requests to Render backend
    app.use("/api/*", async (req, res) => {
      try {
        const url = `${RENDER_BACKEND_URL}${req.originalUrl}`;
        
        const response = await fetch(url, {
          method: req.method,
          headers: {
            "Content-Type": "application/json",
            ...(req.headers.authorization ? { Authorization: req.headers.authorization } : {})
          },
          ...(req.method !== "GET" && req.body ? { body: JSON.stringify(req.body) } : {})
        });

        const data = await response.json();
        
        res.status(response.status).json(data);
      } catch (error) {
        console.error("Proxy error:", error);
        res.status(502).json({ 
          message: "Backend service unavailable",
          error: error.message 
        });
      }
    });
  }

  // Health check endpoint
  app.get("/api/health", async (_, res) => {
    try {
      const response = await fetch(`${RENDER_BACKEND_URL}/api/health`);
      const data = await response.json();
      res.json({ ...data, proxy: true, render_url: RENDER_BACKEND_URL });
    } catch (error) {
      res.status(502).json({ 
        status: "unhealthy", 
        error: "Cannot connect to backend",
        render_url: RENDER_BACKEND_URL
      });
    }
  });

  return createServer(app);
}