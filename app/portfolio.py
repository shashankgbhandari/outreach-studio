import os
import uuid

import chromadb
import pandas as pd
from chromadb.config import Settings


class Portfolio:
    def __init__(self, user_hash: str = "default", file_path: str = None):
        self.user_hash = user_hash
        self.file_path = f"app/resources/users/{user_hash}/portfolio.csv"
        self.data = pd.read_csv(self.file_path) if os.path.exists(self.file_path) else None
        self.chroma_client = chromadb.PersistentClient(
            path="vectorstore",
            settings=Settings(anonymized_telemetry=False),
        )
        self.collection_name = f"portfolio_{user_hash}"
        self.collection = self.chroma_client.get_or_create_collection(name=self.collection_name)

    def has_portfolio(self) -> bool:
        if not os.path.exists(self.file_path):
            return False
        try:
            if len(pd.read_csv(self.file_path)) > 0:
                return True
        except (OSError, pd.errors.EmptyDataError, pd.errors.ParserError):
            pass
        return self.collection.count() > 0

    def load_portfolio(self, force_reload=False):
        if not os.path.exists(self.file_path):
            self.data = None
            return
        if self.data is None:
            self.data = pd.read_csv(self.file_path)

        if force_reload:
            try:
                self.chroma_client.delete_collection(name=self.collection_name)
            except Exception:
                pass
            self.collection = self.chroma_client.get_or_create_collection(name=self.collection_name)

        if self.collection.count() == 0:
            for _, row in self.data.iterrows():
                self.collection.add(
                    documents=[str(row["Techstack"])],
                    metadatas=[{"links": str(row["Links"])}],
                    ids=[str(uuid.uuid4())],
                )

    def update_from_df(self, new_df):
        user_directory = f"app/resources/users/{self.user_hash}"
        os.makedirs(user_directory, exist_ok=True)
        self.file_path = os.path.join(user_directory, "portfolio.csv")
        self.data = new_df.copy()
        self.data.to_csv(self.file_path, index=False)
        self.load_portfolio(force_reload=True)

    def query_links(self, skills):
        if not skills:
            return []
        return self.collection.query(query_texts=skills, n_results=2).get("metadatas", [])
