location = /abc {
    return 301 /abc/;
}

location = /abc/translate {
    return 301 /abc/translate/;
}

location /abc/translate/ {
    alias /home/ubuntu/oi/abc/translate/;
    index index.html;
    try_files $uri $uri/ =404;
}

location ~ ^/abc/(abc[0-9]+)/translate$ {
    return 301 /abc/$1/translate/;
}

location ~ ^/abc/(abc[0-9]+)/translate/$ {
    alias /home/ubuntu/oi/abc/translate/contests/$1/;
    index index.html;
}

location ~ ^/abc/(abc[0-9]+)/translate/(.+)$ {
    alias /home/ubuntu/oi/abc/translate/contests/$1/$2;
}

location /abc/ {
    proxy_pass http://127.0.0.1:5006;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_read_timeout 120s;
}
