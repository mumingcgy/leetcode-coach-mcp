STATUS = """query Status($slug:String!){
 userStatus{isSignedIn}
 question(titleSlug:$slug){status}
}"""
QUESTION = """query Detail($slug:String!){
 question(titleSlug:$slug){titleSlug title translatedTitle content translatedContent
 difficulty isPaidOnly hints similarQuestions topicTags{name slug}}
}"""
DAILY = {
    "cn": "{todayRecord{question{titleSlug}}}",
    "com": "{activeDailyCodingChallengeQuestion{question{titleSlug}}}",
}
RECENT = {
    "cn": """query Recent($user:String!){recentACSubmissions(userSlug:$user){
 submitTime question{titleSlug}}}""",
    "com": """query Recent($user:String!){recentAcSubmissionList(username:$user,limit:20){
 timestamp titleSlug}}""",
}
HISTORY = {
    site: """query History($offset:Int!,$key:String!){
 userStatus{isSignedIn}
 submissionList(offset:$offset,limit:20,lastKey:$key){
 hasNext lastKey submissions{id statusDisplay timestamp lang FIELD}
 }}""".replace("FIELD", field)
    for site, field in (("cn", "url"), ("com", "titleSlug"))
}
ERRORS = "lastTestcase codeOutput expectedOutput compileError runtimeError"
DETAIL = {
    "cn": """query Failure($id:ID!,$code:Boolean!){submissionDetail(submissionId:$id){
 code @include(if:$code) question{titleSlug}
 ... on GeneralSubmissionNode{outputDetail{input FIELDS}}}}""".replace(
        "FIELDS", ERRORS
    ),
    "com": """query Failure($id:Int!,$code:Boolean!){submissionDetails(submissionId:$id){
 code @include(if:$code) FIELDS}}""".replace("FIELDS", ERRORS),
}
CATALOG = {
    "cn": """query Catalog($filters:QuestionListFilterInput!,$skip:Int!){
 userStatus{isSignedIn}
 problemsetQuestionList(categorySlug:"",skip:$skip,limit:100,filters:$filters){
 questions{titleSlug title titleCn difficulty paidOnly status topicTags{name slug}}}}""",
    "com": """query Catalog($filters:QuestionFilterInput!,$skip:Int!){
 userStatus{isSignedIn}
 problemsetQuestionListV2(skip:$skip,limit:100,filters:$filters){
 questions{titleSlug title difficulty paidOnly status topicTags{name slug}}}}""",
}


def filters(site, tag, difficulty):
    result = {}
    if site == "cn":
        if tag:
            result["tags"] = [tag]
        if difficulty:
            result["difficulty"] = difficulty.upper()
    else:
        result["filterCombineType"] = "ALL"
        if tag:
            result["topicFilter"] = {"topicSlugs": [tag], "operator": "IS"}
        if difficulty:
            result["difficultyFilter"] = {
                "difficulties": [difficulty.upper()],
                "operator": "IS",
            }
    return result
