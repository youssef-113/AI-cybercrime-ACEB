import chromadb
from pprint import pprint

# Connect to Chroma Cloud

client = chromadb.CloudClient(
  api_key='ck-BpSwwS39D5NxbKh1zVooW3D3RpPnJ6oKQzwcaHXoEcwx',
  tenant='3431df5d-ac42-4840-89e9-74f33b4ec315',
  database='egyptian_law'
)

# Get all collections
collections = client.list_collections()

print("\n========== CHROMA CLOUD ==========")

if not collections:
    print("No collections found.")

for item in collections:

    collection = client.get_collection(name=item.name)

    print(f"\nCollection: {collection.name}")
    print(f"Total Records: {collection.count()}")

    results = collection.get(
        limit=5,
        include=["documents", "metadatas"]
    )

    for i, chunk_id in enumerate(results["ids"]):

        metadata = results["metadatas"][i] or {}
        document = results["documents"][i]

        print("\n" + "=" * 70)

        print(f"CHUNK ID: {chunk_id}")

        print(f"ARTICLE NUMBER: {metadata.get('article_number')}")
        print(f"LAW: {metadata.get('law')}")
        print(f"CRIME TYPE: {metadata.get('crime_type')}")

        print(f"CHUNK TYPE: {metadata.get('chunk_type')}")
        print(f"PARENT ID: {metadata.get('parent_id')}")

        print("\nFULL METADATA:")
        pprint(metadata)

        print("\nDOCUMENT:")
        print(document)

print("\n========== FINISHED ==========")