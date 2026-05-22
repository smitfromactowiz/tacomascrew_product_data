import scrapy
import json
from lxml import html
import mysql.connector


class ScrewSpider(scrapy.Spider):

    name = "screw"

    allowed_domains = ["www.tacomascrew.com"]

    start_urls = [
        "https://www.tacomascrew.com/Catalog/fasteners/bolts/cap-screws-and-hex-bolts/a193-b7-heavy-hex-bolts/018-634-1"
    ]


    def __init__(self):

        self.conn = mysql.connector.connect(
            host="localhost",
            user="root",
            password="actowiz",
            database="testdb"
        )

        self.cursor = self.conn.cursor()

        self.cursor.execute("""
            CREATE TABLE IF NOT EXISTS products (

                id INT AUTO_INCREMENT PRIMARY KEY,

                product_name TEXT,
                product_number TEXT,
                image_urls LONGTEXT,
                description LONGTEXT,
                price TEXT,
                stock TEXT,
                item_specifications LONGTEXT,
                compliance LONGTEXT,
                restrictions LONGTEXT
            )
        """)

        self.conn.commit()

    def insert_product_data(self, data):

        query = """
            INSERT INTO products (

                product_name,
                product_number,
                image_urls,
                description,
                price,
                stock,
                item_specifications,
                compliance,
                restrictions

            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """

        values = (

            data["product_name"],
            data["product_number"],
            json.dumps(data["image_urls"]),
            json.dumps(data["description"]),
            str(data["price"]),
            str(data["stock"]),
            json.dumps(data["item_specifications"]),
            json.dumps(data["compliance"]),
            json.dumps(data["restrictions"])

        )

        self.cursor.execute(query, values)

        self.conn.commit()

    def closed(self, reason):

        self.cursor.close()

        self.conn.close()

    def parse(self, response):

        slug = response.url.rstrip("/").split("/")[-1]

        search_url = "https://www.tacomascrew.com/api/v1/products"

        yield scrapy.Request(
            url=f"{search_url}?query={slug}",
            callback=self.parse_search
        )

    def parse_search(self, response):

        data = response.json()

        products = data.get("products", [])

        if not products:
            return

        product = products[0]

        product_id = product.get("id")

        category_id = product.get("primaryCategoryId")

        product_url = f"https://www.tacomascrew.com/api/v1/products/{product_id}"

        params = {
            "addToRecentlyViewed": "true",
            "applyPersonalization": "true",
            "categoryId": category_id,
            "expand": "documents,specifications,styledproducts,htmlcontent,attributes,crosssells,pricing,relatedproducts,brand",
            "includeAttributes": "IncludeOnProduct,NotFromCategory"
        }

        query_string = "&".join(
            [f"{k}={v}" for k, v in params.items()]
        )

        full_url = f"{product_url}?{query_string}"

        yield scrapy.Request(
            url=full_url,
            callback=self.parse_product,
            cb_kwargs={
                "product_id": product_id
            }
        )

    def parse_product(self, response, product_id):

        product_data = response.json()

        info = product_data.get("product", {})

        product_name = info.get("shortDescription")

        product_number = info.get("erpNumber")

        uom = info.get("unitOfMeasure") or "EA"

        image_urls = []

        for img in info.get("productImages", []):

            img_url = img.get("mediumImagePath")

            if img_url:
                image_urls.append(img_url)

        description_html = info.get("htmlContent", "")

        description = []

        if description_html:

            tree = html.fromstring(
                f"<div>{description_html}</div>"
            )

            description = [
                d.strip()
                for d in tree.xpath("//text()")
                if d.strip()
            ]

        item_specifications = []

        for attr in info.get("attributeTypes", []):

            key = attr.get("label") or attr.get("name")

            values = attr.get("attributeValues", [])

            for val in values:

                value = (
                    val.get("valueDisplay")
                    or val.get("value")
                )

                if key and value:

                    item_specifications.append({
                        "key": key,
                        "value": value
                    })

        compliance = []

        restrictions = []

        for attr in product_data.get("attributes", []):

            attr_name = attr.get("name", "").lower()

            value = (
                attr.get("valueDisplay")
                or attr.get("value")
            )

            if not value:
                continue

            if "compliance" in attr_name:
                compliance.append(value)

            if "restriction" in attr_name:
                restrictions.append(value)

        temp_data = {
            "product_name": product_name,
            "product_number": product_number,
            "image_urls": image_urls,
            "description": description,
            "item_specifications": item_specifications,
            "compliance": compliance,
            "restrictions": restrictions,
            "product_id": product_id,
            "uom": uom
        }

        inventory_url = (
            "https://www.tacomascrew.com/"
            "api/v1/realtimeinventory"
        )

        inventory_payload = {
            "productIds": [product_id]
        }

        yield scrapy.Request(
            url=inventory_url,
            method="POST",
            body=json.dumps(inventory_payload),
            callback=self.parse_inventory,
            cb_kwargs={
                "temp_data": temp_data
            }
        )

    def parse_inventory(self, response, temp_data):

        inventory_json = response.json()

        stock = 0

        for item in inventory_json.get(
            "realTimeInventoryResults", []
        ):

            if item.get("productId") == temp_data["product_id"]:

                stock = item.get("qtyOnHand", 0)

        temp_data["stock"] = stock

        price_url = (
            "https://www.tacomascrew.com/"
            "api/v1/realtimepricing"
        )

        price_payload = {
            "productPriceParameters": [
                {
                    "productId": temp_data["product_id"],
                    "unitOfMeasure": temp_data["uom"],
                    "qtyOrdered": 1
                }
            ]
        }

        yield scrapy.Request(
            url=price_url,
            method="POST",
            body=json.dumps(price_payload),
            callback=self.parse_price,
            cb_kwargs={
                "temp_data": temp_data
            }
        )

    def parse_price(self, response, temp_data):

        price_json = response.json()

        price = None

        for item in price_json.get(
            "realTimePricingResults", []
        ):

            if item.get("productId") == temp_data["product_id"]:

                price = item.get("unitNetPrice")

        data = {
            "product_name": temp_data["product_name"],
            "product_number": temp_data["product_number"],
            "image_urls": temp_data["image_urls"],
            "description": temp_data["description"],
            "price": price,
            "stock": temp_data["stock"],
            "item_specifications": temp_data["item_specifications"],
            "compliance": temp_data["compliance"],
            "restrictions": temp_data["restrictions"]
        }

        self.insert_product_data(data)

        yield data