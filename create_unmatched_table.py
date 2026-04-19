#!/usr/bin/env python3
"""Create the unmatched_records table in SQL Server"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from database.models_sqlserver import SQLServerConnection

# SQL to create the unmatched_records table
CREATE_TABLE_SQL = """
IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'unmatched_records')
BEGIN
    CREATE TABLE unmatched_records (
        id INT PRIMARY KEY IDENTITY(1,1),
        title NVARCHAR(MAX) NOT NULL,
        link NVARCHAR(500),
        description NVARCHAR(MAX),
        pub_date DATETIME2,
        source_file NVARCHAR(200),
        data_source NVARCHAR(100),
        
        extraction_attempt NVARCHAR(MAX),
        filing_category NVARCHAR(100),
        filing_score DECIMAL(5,2),
        
        suggested_symbol NVARCHAR(20),
        review_status NVARCHAR(50) DEFAULT 'NEW',
        reviewer_notes NVARCHAR(MAX),
        
        created_at DATETIME2 DEFAULT SYSDATETIME(),
        reviewed_at DATETIME2
    );
    
    CREATE INDEX idx_unmatched_source ON unmatched_records(source_file);
    CREATE INDEX idx_unmatched_status ON unmatched_records(review_status);
    CREATE INDEX idx_unmatched_date ON unmatched_records(created_at);
    
    PRINT 'unmatched_records table created successfully';
END
ELSE
BEGIN
    PRINT 'unmatched_records table already exists';
END;
"""

def main():
    try:
        db = SQLServerConnection()
        db.connect()
        
        # Execute the CREATE TABLE statement
        db.execute(CREATE_TABLE_SQL)
        db.commit()
        
        print("✓ unmatched_records table created/verified")
        
        # Verify the table exists
        result = db.fetch_one(
            "SELECT COUNT(*) as count FROM unmatched_records",
            ()
        )
        if result:
            print(f"✓ Table verified: {result['count']} existing records")
        
        db.connection.close()
        return 0
        
    except Exception as e:
        print(f"✗ Error: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())
