#!/usr/bin/env python3
"""Create the file_issues table in SQL Server"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))

from database.models_sqlserver import SQLServerConnection

# SQL to create the file_issues table
CREATE_TABLE_SQL = """
IF NOT EXISTS (SELECT * FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_NAME = 'file_issues')
BEGIN
    CREATE TABLE file_issues (
        id INT PRIMARY KEY IDENTITY(1,1),
        timestamp DATETIME2 DEFAULT SYSDATETIME(),
        url NVARCHAR(500) NOT NULL,
        file_type NVARCHAR(20),         -- e.g., 'pdf', 'xml', 'zip', 'xlsx'
        issue_type NVARCHAR(100),       -- e.g., 'EXTRACTION_FAILED', 'UNKNOWN_TYPE', 'CORRUPT_FILE'
        message NVARCHAR(255),          -- Error or issue description
        sample NVARCHAR(500)            -- Sample of problematic content
    );
    
    CREATE INDEX idx_file_issues_timestamp ON file_issues(timestamp DESC);
    CREATE INDEX idx_file_issues_type ON file_issues(file_type);
    CREATE INDEX idx_file_issues_issue ON file_issues(issue_type);
    
    PRINT 'file_issues table created successfully';
END
ELSE
BEGIN
    PRINT 'file_issues table already exists';
END;
"""

def main():
    try:
        db = SQLServerConnection()
        db.connect()
        
        # Execute the CREATE TABLE statement
        db.execute(CREATE_TABLE_SQL)
        db.commit()
        
        print("✓ file_issues table created/verified in SQL Server")
        
        # Verify the table exists
        result = db.fetch_one(
            "SELECT COUNT(*) as count FROM file_issues",
            ()
        )
        if result:
            print(f"✓ Table verified: {result['count']} existing records")
        
        db.connection.close()
        return 0
        
    except Exception as e:
        print(f"✗ Error: {e}")
        import traceback
        traceback.print_exc()
        return 1

if __name__ == "__main__":
    sys.exit(main())
