"""常駐サーバー・フック・起動の処理。

仮想環境の外の Python からも import されるため、このパッケージと `shared`・`launch` の `__init__.py` は、ほかのモジュールを import しない。
"""
