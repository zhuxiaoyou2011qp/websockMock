# 背景
实现可以识别模板的自动化测试工具的模板描述，前后端用json通讯，报文格式不是固定的，可能有如下案例。
案例1：
请求报文：
{
    "reqId": "dfe2222", #uuid
    "source": "a",
    "dest": "b",
    "type": "getName", #请求类型
    "data": {

    }
}
回复报文：
{
    "reqId": "dfe2222", #uuid
    "source": "b",
    "dest": "a",
    "type": "getName", #请求类型,可选
    "result":0, #结果，当结果不为0，则参考erroInfo内容
    "data": {

    },
    "errorInfo":{
        "code":33445,
        "msg":"dfdf"
    }
}
总结：1.请求reqId和回复reqId要匹配,都为字符串；2）source和dest是可选字段，回复时要反转；3）出错时回复result不为零，错误信息在外层的errorInfo; 4）reqId，source,dest字段名可能不确定，可能为id, src, dst;5）请求类型type是必填项， 字段名可能是type或者instruct

案例2：
请求报文：
{
    "reqId": 12,  #请求id为数字，报文紧凑
    "instruct": "getName", #请求类型,可选
    "data": {

    }
}
回复报文：
{
    "reqId": 12,
    "result":0, #结果，当结果不为0，则参考erroInfo内容
    "instruct": "getName", #请求类型,可选
    "data": {
        "errorInfo":{
        "code":33445,
        "msg":"dfdf"
        }
    }
}
总结：1.请求reqId和回复reqId要匹配,都为数字；2）当result不为0时，errorInfo在data子节点;3）请求类型type是必填项， 字段名可能是type或者instruct
