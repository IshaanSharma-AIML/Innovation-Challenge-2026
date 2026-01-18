# models.py
from pydantic import BaseModel
from typing import Optional, List, Dict, Any

class UserRegister(BaseModel):
    email: str
    password: str
    name: str

class UserLogin(BaseModel):
    email: str
    password: str

class ProjectCreate(BaseModel):
    projectName: str
    projectInfo: str
    dbHost: str
    dbUser: str
    dbPassword: str
    databaseName: str
    dbPort: Optional[str] = "3306"
    dbInfo: str
    botName: str
    botAvatar: Optional[str] = None

class ProjectUpdate(BaseModel):
    projectName: Optional[str] = None
    projectInfo: Optional[str] = None
    dbHost: Optional[str] = None
    dbUser: Optional[str] = None
    dbPassword: Optional[str] = None
    databaseName: Optional[str] = None
    dbPort: Optional[str] = None
    dbInfo: Optional[str] = None
    botName: Optional[str] = None
    botAvatar: Optional[str] = None

class AnalysisRequest(BaseModel):
    naturalLanguageQuery: str
    conversationId: Optional[str] = None
    projectId: str

class MessageCreate(BaseModel):
    conversationId: str
    role: str
    content: str
    queryType: Optional[str] = None
    generatedSql: Optional[str] = None
    userId: Optional[str] = None

class MessageUpdate(BaseModel):
    isImportant: bool

class ConversationCreate(BaseModel):
    projectId: str
    title: Optional[str] = None
    firstMessage: Optional[str] = None

class ConversationUpdate(BaseModel):
    title: Optional[str] = None
    isArchived: Optional[bool] = None

class VisualizationCreate(BaseModel):
    conversation_id: str
    message_id: str
    user_id: str
    project_id: str
    title: str
    chart_type: str
    chart_data: str
    query_used: str
    data_summary: Optional[str] = None